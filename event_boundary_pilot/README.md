# Event boundary pilot

**The question.** When the pixel-based cut detector proposes a transition in a short movie clip, do people judge that an event boundary occurred, compared with clips where it proposes none?

**What an answer can show.** Participants judge whole three-second clips, and nothing marks the proposed moment. A yes can refer to anything that happens in the clip. So the pilot measures a window-level association between detector proposals and boundary judgements, in these sampled clips, under these instructions. It does not measure agreement at the exact proposed moment, the detector's accuracy, recall or specificity, or how often event boundaries occur in movies. There is no independent record of where the events really change.

`event_boundary_pilot` is a jsPsych 7 experiment for the Digital Brain Project's deployment server (dbdeploy) and the Experiment Factory site. Each participant watches silent 3-second clips. About half hold a proposed transition, and half come from stretches where the detector proposed none (no-proposal clips; the code calls them foils). After each clip, the participant answers **Event boundary** or **No event boundary**. Nobody marks frames.

The repository holds the code, the trial builder, the scoring script, tests and a small synthetic fixture. The real study is built into a private folder. Only its `study/` folder is uploaded to the study address: the clips, plus a manifest and lists that give each clip a neutral trial ID. The private `key.csv` says which trial IDs hold a proposed transition, and the scoring script reads it. No dataset clip, identifier or clip description is kept in this repository.

## Design

- **Research clips.** The current build has 104: 52 proposal clips and 52 no-proposal clips. Each lasts 3 seconds.
- **Lists.** There are 8 fixed lists. Each holds **65 research clips plus 4 control items**, 69 clips in all. Four lists hold 33 proposal clips and 32 no-proposal clips, and four the reverse. Every research clip appears on 5 different lists.
- **Whole session.** 2 example clips, 4 practice clips and the 69 list clips: 75 clips. Clip playback alone takes about 225 seconds.
- **Sample.** The plan is 40 participants, 5 per list. That gives about **40 × 65 ÷ 104 = 25 judgements per clip**, or 1,300 per kind of clip, before returns, timeouts and excluded trials. The actual count per list depends on who completes; dbdeploy assigns each new participant to the least occupied list.
- **Matching.** Proposal and no-proposal clips are matched in total number and clip length only, never in pairs. See [What is not matched](#what-is-not-matched).

## What a participant does

1. **Consent.** The Stanford IRB protocol 79011 text, word for word, as in `video_rating_pilot`. Declining records nothing.
2. **Instructions.** Three short pages. The first gives the clip count, the time and the completion bonus. The second asks the standard event segmentation question, adapted to single clips (Newtson, 1973; Zacks, Tversky and Iyer, 2001): whether, in the clip, one natural and meaningful unit of activity ends and another begins. It says there are no right or wrong answers, and to use one's own judgment. The third says, neutrally, that a change of camera view can happen within the same activity or at the start of a new one, and that a new activity can also begin without a change of view.
3. **Two example clips**, one with and one without an event boundary. Each caption says what happens in the clip and which answer we chose, with the reason. Continue unlocks once the clip has played.
4. **How to answer.** Each clip plays once, automatically. After it ends, **F** or the left button means *Event boundary*, and **J** or the right button means *No event boundary*.
5. **Four practice clips.** After each one, a page shows the participant's answer, the answer we would give and our reason. It never says right or wrong. The captions and feedback describe what happened in each clip and give the answer we chose with its reason, in the form "We saw the same activity throughout, so we chose No event boundary." They state no general rule about camera cuts. Practice crosses both answers with clips that do and do not change camera view.
6. **The main list:** 69 clips in a fixed random order, with no feedback. A progress bar shows how far along the participant is, and there is a short break halfway.
7. **The end.** The study ends by itself after the last clip. The host page then says it is complete, makes the final save and returns the participant.

Data are saved after consent and after every practice and main-list clip but the last, whose answer is in the host's final save. A complete session of the current build makes **74 saves**: 1 after consent, 4 in practice, 68 in the main list and the final one.

**Control items.** Each list holds four control items, recorded as `attention_check` rows. Two are obvious splices of unrelated scenes, with the intended answer Event boundary. Two are continuous shots, with the intended answer No event boundary. Answering yes to every cut would therefore match all four, so they cannot show that someone attended to the task. They are descriptive only: they are **never used to exclude a participant, reject a submission or reduce pay**. The same holds for practice answers.

**Sound.** Every clip is silent. The builder drops sound from all clips, because only some source videos have it and the task is visual.

**Completion bonus.** The instructions say "you will receive a bonus of $X for completing all clips", with X taken from `completion_bonus_usd` in `stimuli.js` (default $0.80, as in `video_rating_pilot`). Every participant who finishes is eligible. Neither the experiment nor the deployment server pays it. On dbdeploy, the operator approves the submissions, then runs `dbdeploy bonus prepare` and `dbdeploy bonus pay` from their own machine; the amount is the study file's `[bonus]` setting (see [Deployment](#deployment)). The scoring script writes no payment list for a dbdeploy export, because it names people by session pseudonym. For an export that carries Prolific IDs, the scoring script writes the payment list at the amount the operator passes as `--bonus-usd`, and the operator pays it with Prolific's bulk bonus. Put the same amount in the Prolific study description.

**Timing.** The estimate is 13 minutes. A local demo run of an earlier, 74-clip build took 8.5 minutes in all. On 2026-12-28 the pilot was taken from arrival to scored export on a local copy of the deployment server (dbdeploy). The measured time was about 4 minutes of loading, clip playback and fixed waits, and about 13 minutes for a person who reads every page.

The video is large: the widest 16:9 frame that fits the window, up to 1280 px. Each clip plays once in normal playback; there is no replay button.

## Analysis plan

This plan is fixed before any data are seen. `python3 -m analysis.event_boundary` implements it (see [Scoring](#scoring)).

**Valid judgements.** One snapshot per participant: the earliest final save, else the latest progress save. Sessions that were freed, ended early or (by default) never finished are excluded. A main-list judgement counts when it names this build and a clip in the key, the clip played fully, did not time out or fail, and an answer was given. Within that snapshot, a participant's first valid answer to a clip is the only one counted. Reloading the page starts the study over, so the final save of someone who reloaded partway holds, and the scorer counts, their second viewing of the clips they had already seen. The first viewings are in the server's raw export (`dbdeploy export --raw`). This holds for dbdeploy, which keeps every save; Experiment Factory overwrites the earlier progress save, so its results do not hold them.

**Primary measure: the difference in yes rates.** For each research clip, take the share of its valid judgements that say Event boundary. Average these shares with equal weight over the proposal clips, and separately over the no-proposal clips. The headline is the proposal mean minus the no-proposal mean, in percentage points. A clip nobody judged validly stays missing; it never counts as zero. The report gives both means, the difference, the clips and judgements behind each, and valid and excluded judgements by list and kind of clip.

**Interval.** A 95% percentile interval from resampling whole participants, with replacement, within each list: every list keeps its number of participants, and each participant's answers stay together. The scorer draws 2,000 resamples from a fixed seed, so a rerun gives the same interval. The interval is conditional on these clips. With about five people per list it is approximate.

**Leave one video out.** The difference is recomputed without each source video in turn, and the report gives the range of shifts. This shows how much the result rests on any single video.

**Three robustness checks**, each with its own interval:

1. **Single-proposal windows only.** Only proposal clips holding exactly one proposed transition (37 of 52), against all no-proposal clips.
2. **Without the largest video.** Without the one source video that supplies the most proposal clips (ten of 52 in the current build), dropping its clips of both kinds.
3. **Within shared videos.** Only source videos that supply both kinds of clip (18 videos, 22 proposal and 18 no-proposal clips). Clips are averaged within each video first, then videos are averaged with equal weight. A video enters only when at least one clip of each kind has a valid judgement; the report says how many of the eligible videos contributed ("N of M videos contributed"), and the row's clip and judgement counts cover only the contributing videos.

**Secondary measure.** For each clip, the share judging a boundary with a 95% Wilson interval, and the majority answer. For each kind of clip, the share of judged clips that a strict majority calls a boundary, with ties in the denominator. This Wilson interval treats clips as independent, which shared viewers and source videos do not justify.

**Practice and control items** are reported per participant as the share matching the intended answer. They never exclude anyone.

## What is not matched

The clips were sampled from what the detector proposed and are not otherwise balanced. These differences are part of the design, and the results should be read with them in mind. They are not causes the pilot can separate.

- **Visual change.** Proposal clips carry far more frame-to-frame change. In a 10 Hz grey-scale sample at 64 × 36 pixels, the median clip's largest step in mean absolute pixel difference was 37.8 for proposal clips and 7.9 for no-proposal clips, on a 0–255 scale. The typical step within a clip was smaller for proposal clips (median 2.0 against 3.3), so the difference is a sudden change, not more motion throughout. The detector proposes transitions where the picture changes a lot, so this is expected. Viewers may be responding to the change in the picture itself.
- **Position.** Every no-proposal clip is centred on its sampled moment, 1.5 s in, and none touches the start or end of its source video. Of the 52 proposal clips, 42 are centred on the proposal. The other 10 sit at a video's start or end, so their window shifts and the proposal falls between 1.17 and 2.00 s into the clip. The median proposal clip comes from 40% of the way through its source video, against 60% for no-proposal clips.
- **Skipped proposals.** A proposal needs one second of footage on each side. 20 proposals were skipped because they fell too close to a video's start or end. Another 5 came from footage reserved for the examples, practice and control items, and 2 repeated footage already used. The clips with a skipped proposal may have included a larger share of clear changes of scene.
- **Several proposals in one window.** 15 of the 52 proposal clips hold two to five proposed transitions.
- **Clustering.** 34 source videos supply proposal clips and 52 supply no-proposal clips; 18 supply both. One source video supplies ten proposal clips, spread across several lists. About half the no-proposal clips come from videos with a proposal elsewhere. Some clips overlap in footage, so a participant may recognise a scene.

## Time limits

They follow `video_rating_pilot`, and live in `eventBoundaryLimits` in `helpers.js`:

- Consent allows 10 minutes. Each instruction page, example, feedback page, break and intro screen allows 2 minutes, with a warning in the last 30 seconds.
- After a clip ends, the participant has 30 seconds to answer, with a countdown in the last 10.
- If the browser refuses autoplay, a Play button appears and must be pressed within 30 seconds.
- Loading and buffering never use up an allowance.
- A timed-out clip is recorded unanswered, and the study moves on. A third timed-out clip, or a timed-out screen, ends the session on a page asking the participant to return the submission. That ending calls `dataSync()` but never finishes the trial, so the session cannot be completed.

## Files

```
event_boundary_pilot/
  config.json                  run assets for the host; estimated time 13 minutes
  stimuli.js                   study address (study_base, the hosted build) and completion_bonus_usd
  study.js                     manifest and list validation, list assignment (also used by Node tests)
  helpers.js                   time limits, timer, frame size, clip prefetching
  plugin-boundary-judgement.js one trial: autoplay, two answers, timeouts, media errors
  consent.js                   IRB 79011 text, identical to video_rating_pilot/consent.js
  experiment.js                loading, consent, instructions, examples, practice, main list, inactivity endings
  style.css
  fixture/                     synthetic study (CC0 test-pattern clips) used by the tests
scripts/event_boundary_trials.py      trial builder (Python 3.10+, ffmpeg)
scripts/serve_event_boundary_demo.py  private local demo server
analysis/event_boundary.py            scoring (python3 -m analysis.event_boundary)
tests/event_boundary_pilot.test.js    Node tests of the experiment code and fixture
tests/test_event_boundary.py          builder, scoring and demo server tests on synthetic media and records
tests/event_boundary_synthetic.py     synthetic inputs; rebuilds the fixture
```

## The study address

The experiment loads `manifest.json` and `lists.json` from **one folder**, `study_base` in `stimuli.js`. Each clip path in the manifest resolves against the manifest's `base_url` (`./`, the same folder). Addresses with credentials, query strings or fragments are rejected. The synthetic study in `fixture/` is for the tests and is not the default.

**Where the build is served.** The current build is served from the public survey media bucket that also holds the `video_rating_pilot` clips, at

```
https://storage.googleapis.com/dbp-survey-media-b50153f8/event_boundary_pilot/<build_id>/
```

with `<build_id>` the manifest's `build_id`. `study_base` points there. Only the build's `study/` folder is uploaded: `manifest.json`, `lists.json` and `clips/`, never `key.csv` or `build-report.json`. Upload JSON as `application/json` and clips as `video/mp4`.

**A new build gets a new folder.** Never overwrite or delete a served build, because sessions already recorded name its `build_id`. Upload the new build's `study/` folder under its own `build_id`, then change `study_base` to that folder in a new commit, and pin the dbdeploy study to that commit.

The served files say nothing about the answer or the dataset. A main trial is only `trial_id` (`t001`, `t002`, …) and `video_url` (`clips/t001.mp4`). Examples, practice clips and control items also carry their intended answer, and examples and practice clips their caption or feedback, because the page shows them or records whether an answer matches. The manifest's `build_id` is a fingerprint of the build's key; every recorded row carries it.

**Blinding.** Which trial IDs hold a proposal is set by a private seed, kept outside the repository and never served. The public seed in `lists.json` only fixes which no-proposal windows were sampled. Without the private seed, neither the code nor the served manifest and lists can recover the split: the trial IDs and the make-up and order of every list come from the private seed, and each clip's lists are drawn at random rather than as a fixed run, so which lists a clip sits on says nothing about its kind. The clips themselves are the stimuli, so anyone who runs a cut detector on them could still find the proposals; the blinding protects the labels, not the footage.

The host must serve H.264 MP4 with byte-range support, and allow cross-origin GET from the deploy site (CORS) so clips can be prefetched. Without CORS, clips still play, but each one loads only when its trial starts.

## Building trials

```sh
python3 scripts/event_boundary_trials.py /private/dbp-event-boundary/inputs /private/dbp-event-boundary/build-v2 \
  --selection /private/dbp-event-boundary/selection-v2.json \
  --id-seed-file /private/dbp-event-boundary/id-seed-v2.txt
```

The input folder holds `cuts/**/<block>.json`, one file per block listing each video's proposed frames (`cut_frames`), and `videos/**/<block>/<video>.mp4`. The output folder must be new or empty. It receives `study/` (what is uploaded), `key.csv` and `build-report.json`.

The private ID seed comes from `--id-seed-file`; the builder refuses to run without one, or with one equal to the public seed. Make it a long random string, for example `python3 -c "import secrets; print(secrets.token_hex(32))"`, and keep it with the private build. `build-report.json` records only its SHA-256 fingerprint.

Other options, with their defaults: `--context 1.5` (half the clip length, at least 1.0 s), `--judges 5` (how many lists each research clip appears on; judgements per clip are this times the participants completing each list), `--candidates-per-list 35` (the most proposal clips per list; the list count rounds up, so lists may hold fewer), `--seed event-boundary-v1` (public), `--size 1280x720`, `--crf 23`. The same inputs and both seeds give the same trials, lists and `build_id`.

**Proposal times use each video's own frame rate.** Frame `n` is at `n / fps` seconds from the first frame.

**Proposed transitions.** Every entry in `cut_frames` is a trial. Its clip lasts `2 × context` seconds (3.0 s by default) and is centred on the proposal. Near a video's start or end, the clip shifts to stay inside the video. The proposal always stays at least 1.0 s from both ends of its clip, and `cut_offset_s` records where in the clip it falls. A proposal is skipped, and counted by reason in `build-report.json`, when:

- `video_too_short`: the video is shorter than one clip.
- `cut_near_video_edge`: the proposal is within 1.0 s of the video's start or end.
- `duplicate_footage`: the video is an excerpt of another video, and the proposal repeats one already made there (see `same_footage` below).
- `reserved_footage`: the video, or one sharing its footage, supplies a practice, example or control clip.

**No-proposal clips (foils)** are matched in number to the proposal clips. A no-proposal clip is centred at least `max(1.5 s, context)` from every proposal and from both video edges, so it never holds a proposal. Proposals in an excerpt video count as proposals in its source. No-proposal clips come one per video while unused videos remain, alternating between videos with and without proposals, and the centre is drawn uniformly from the allowed time, snapped to a frame, using the public seed. Excerpt videos and reserved footage never supply them. A no-proposal clip means "no proposed transition", not "no boundary": the detector misses soft transitions.

**Clips** are exported from `clip_start` to `clip_end` with no marker, letterboxed to 1280×720. They are silent H.264 High with yuv420p at the source frame rate and `+faststart`.

**The key.** `key.csv` gives, for each trial ID, `source` (`pixel_cut` or `foil`), `block`, `video`, `candidate_frame`, `candidate_time`, `context_seconds`, `clip_start`, `clip_end`, `cut_offset_s`, `fps`, `video_duration`, `footage` (the source video whose footage the clip shows; an excerpt names its source), `proposals_in_window` (proposed transitions inside the clip's window, counted once on the source footage; 0 for a no-proposal clip) and `build_id`.

**Lists.** Every research clip goes to `--judges` different lists, drawn at random and weighted by the room each list has left; a list with exactly as much room as there are clips still to deal is always taken, so list sizes differ by at most one. The number of lists is `ceil(proposal clips × judges / candidates-per-list)`. Each list pairs its proposal clips with an equal or nearly equal number of no-proposal clips, adds every control item at evenly spaced positions, and is ordered at random. Dealing and ordering use the private seed as well as the public one. Clips from the same video are kept apart where possible. The host's `group_index` chooses the list as `group_index % lists`. Without one, a hash of the Prolific ID chooses; a preview chooses at random.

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

`same_footage` declares that `video` shows `source` from `offset` seconds onward. A clip with two segments joins them; the two yes control items are two unrelated scenes, 1.5 s each. The hand-picked clips come from videos that supply no main trial. Practice has two clear boundaries and two clear non-boundaries, each pair with and without a change of view. Write each caption and feedback as what happened and the answer we chose, with its reason, and no general rule about camera views.

## Local demo

```sh
python3 scripts/serve_event_boundary_demo.py --build /private/dbp-event-boundary/build-v2 \
  --save-dir /private/demo-saves
```

Open the printed `http://127.0.0.1:8790/` in Chrome (`?group_index=3` picks list 4). The server listens on this machine only. It serves the experiment from this folder and the build's `study/` folder at `/study/`, with byte ranges. The page mirrors the host contract: `window.efVars`, `window.dataSync()` after consent and after each clip but the last, and an upload when the session finishes. With `--save-dir`, each save is written as a session record that the scoring script reads; saves must carry the session name the server issued. jsPsych 7.3.1 loads from the jsDelivr CDN unless `--jspsych-dir` names a local copy, such as a deploy server's `static/jspsych7`.

## Deployment

The host loads the assets in `config.json`, calls `event_boundary_pilot_init()` and runs `event_boundary_pilot_experiment`, exactly as for `video_rating_pilot`. The first trial checks the window (at least 1000 × 520 with a mouse or trackpad), then loads and validates the manifest and lists, and retries on failure. A dbdeploy study file sets `experiment = "event_boundary_pilot"` and `lists` to the number of lists in the build. It omits `lists_file`, because the lists live at the study address. It also sets the completion bonus, in cents, to match `completion_bonus_usd` in `stimuli.js`:

```toml
[bonus]
amount_cents = 80
```

Set this before `dbdeploy study create`. A study created without it cannot pay the bonus through dbdeploy, and later edits to the study file do not change that.

This experiment never redirects, never calls Prolific and never starts another jsPsych instance.

**Consent and recruitment.** The experiment shows the Stanford IRB protocol 79011 consent text. The required Prolific filters are: located in the United States, ages 18 to 50, fluent English, desktop only. Before any launch, the operator must confirm that protocol 79011 covers this task and that its approval is in date.

## Recorded data

Every row carries `exp_id`, `study_id`, `build_id`, `list_id`, `list_seed`, `assignment_mode`, `group_index`, `list_length`, `video_frame_width`, `video_frame_height`, `consent_given`, `consent_time`, `PROLIFIC_PID`, `STUDY_ID`, `SESSION_ID`, and the session summary `timed_out_clip_count`, `ended_early` and `early_end_reason`.

Each clip is a `boundary_judgement` row with:

- `clip_id` (the manifest trial ID), `exp_stage` (`practice` or `main`), `trial_role` (`practice`, `main` or `attention_check`), and `list_position` (1-based; null in practice).
- `response` (`boundary`, `no_boundary`, or null), `response_method` (`key` or `button`), and `rt` in ms from the end of the clip.
- `timed_out` and `timeout_step` (`response` or `start`), `played_fully`, `media_error`, `playback_start_delay_ms`, `stall_ms`, `clip_seconds` and `trial_duration_ms`.
- How the clip was watched, recorded only: nothing the participant sees depends on it, and no answer is excluded for it. `hidden_count` and `hidden_ms` say how often and for how long the page was hidden (another tab or a minimized window) between the start and end of play. `hidden_clip_seconds` is how much of the clip passed meanwhile: Chrome pauses a silent clip in a hidden page but plays on one with sound. `window_unfocused` is true if the browser window lacked focus at any time during play. `playback_rates` lists the speeds in order (`[1]` normally) and `playback_rate_changed` is true if it was ever other than 1. These are null when the clip never started to play, and add up over retries. `window_width_at_start` and `window_height_at_start` are the window's inner size in CSS pixels when the clip starts, and `smallest_window_width` and `smallest_window_height` the smallest of each from then until the row is finished, answering included: the frame keeps its size, so a smaller window can push part of the picture or the buttons off the screen. `pixel_ratio_at_start` is `devicePixelRatio`, and `pixel_ratio_changed` is true if it changed in that time, as zooming does. These are null too when the clip never started. `retry_count` and `earlier_errors` list the errors before each retry; `media_error` still holds only the final one.
- For practice clips and control items, `expected_response` and `matches_expected` (null when unanswered). This records agreement with the intended answer; it is not a grade.

The two `example` rows add `played_fully` (the clip reached its end at least once) and `media_error`.

The `end` row, written without a click just before the study ends, adds `practice_total`, `practice_matching_count`, `attention_total` and `attention_matching_count`. An inactivity ending writes an `inactivity_end` row, as in `video_rating_pilot`.

## Scoring

```sh
python3 -m analysis.event_boundary --export /private/export --key /private/build/key.csv \
  --out /private/results
```

The input can be a dbdeploy export folder, Experiment Factory result JSON, or the demo's save folder. `--key` is the build's private `key.csv`, like the label key of `video_rating_pilot`. `--bonus-usd` is the promised completion bonus; it is needed only for an export that carries Prolific IDs, and a dbdeploy export ignores it. `--out` must be new or empty, and outside this repository; the scorer refuses a folder inside it, because `bonus.csv` can hold Prolific IDs. The builder likewise refuses an output folder inside this repository.

The scorer follows the [analysis plan](#analysis-plan). A main-trial row is excluded when its `build_id` differs from the key's (`wrong_build`), when its `clip_id` is not in the key (`not_in_key`), or when the clip timed out, failed to play, did not play fully or was not answered. `--include-partial` also scores valid trials of unfinished sessions, as a sensitivity check written to a separate folder.

- `report.md`: the question and its scope, the primary difference with its interval, the three robustness checks, the interrupted viewings, the leave-one-video-out range, valid judgements by list, the secondary majority measure, and participant summaries.
- `contrast.csv`: the primary difference and each robustness check, with both means, the 95% resampling interval in percentage points, and the clips and judgements behind each. For the shared-video check, `videos` counts the contributing videos and `videos_eligible` those that supply both kinds of clip.
- `leave_one_video_out.csv`: the primary difference without each source video, and its shift.
- `coverage.csv`: participants and included and excluded judgements by list and kind of clip.
- `trials.csv`: per research clip, including clips nobody judged, the number of judgements, the proportion judging a boundary with a 95% Wilson interval, and the majority answer.
- `sources.csv`: the secondary measure; for each kind of clip, the share of judged clips a strict majority calls a boundary, with a 95% Wilson interval. Ties count as not boundary.
- `participants.csv`: practice and control-item answers matching the intended answer, example clips not played to their end, page loads (more than one means a reload; empty when the export does not say), timed-out clips, completion and `bonus_eligible`. Nobody is excluded for a reload.
- `bonus.csv`: the payment list, one `PROLIFIC_PID,amount` line for each participant whose session finished (not ended early or freed), at the `--bonus-usd` amount, ready for Prolific's bulk bonus. It is not written for a dbdeploy export, whose sessions carry pseudonyms in place of Prolific IDs; the report then says that the operator pays with `dbdeploy bonus prepare` and `dbdeploy bonus pay`.
- `judgements.csv`: the audit of every main-trial row, with its exclusion reason and viewing record. Also `provenance.json` (input hashes, `build_id`, bonus amount, null for a dbdeploy export, and the resampling settings).

## Tests

```sh
node --test
python3 -m unittest discover -s tests -p 'test_*.py'
python3 -m tests.event_boundary_synthetic event_boundary_pilot/fixture   # rebuild the fixture
```

The builder tests generate synthetic videos with known cuts at 25 and 30 fps, plus an excerpt video, a video without sound and a video shorter than a clip. On real encodes, they check the proposal time at the native frame rate, the skip reasons, the shifted clip of a proposal near the end, foil distances, that the served files hold only trial IDs, clip addresses and the practice and control answers, the key with its `footage`, `proposals_in_window` and `build_id`, list balance, that the public seed alone reproduces neither the trial labels nor the lists, that which lists a clip sits on does not reveal its kind across private seeds, letterboxing, that no clip has sound, faststart, and that the cut lands at `cut_offset_s`. They skip without ffmpeg. The scoring tests check the primary difference, its participant-resampling interval, the robustness checks (including a shared video with no judged no-proposal clip, which must not count as contributing) and the leave-one-video-out shifts on hand-made records, and that a dbdeploy export gets no payment list.

## Fixture provenance

Every clip in `fixture/clips/` is generated by FFmpeg from flat colours and a moving white square, by `tests/event_boundary_synthetic.py`. The fixture tests the interface only; its patterns and captions do not show what participants see. The clips are dedicated to [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/).

## References

- Newtson, D. (1973). Attribution and the unit of perception of ongoing behavior. *Journal of Personality and Social Psychology, 28*(1), 28–38.
- Zacks, J. M., Tversky, B., & Iyer, G. (2001). Perceiving, remembering, and communicating structure in events. *Journal of Experimental Psychology: General, 130*(1), 29–58.
