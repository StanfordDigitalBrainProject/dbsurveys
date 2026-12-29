# dbsurveys

`video_rating_pilot` is a jsPsych 7 survey for the Digital Brain Project's deployment server (dbdeploy) and the Experiment Factory site (expfactory-deploy). It runs the **overlay validation study**. Participants watch real dataset clips and report what was added on top of the picture. Their answers score how accurate the Digital Brain Project's automated labels are, against two sources:

1. the classification pipeline `qwen3_vl_text_origins_compact_v1`;
2. the two fields stored on the dataset website, "On-screen text" and "Overlaid text or logos".

Each participant gives consent, reads definitions with real example frames, does five real practice clips with feedback, then rates 16 test clips. While each clip plays, two keys timestamp moments without pausing or slowing the video:

- **Space:** the participant notices captions or subtitles. The first press is the primary caption notice time.
- **D:** something is distracting or inappropriate.

Presses may repeat. Each one briefly highlights its label in a one-line key reminder under the video, and the status line confirms it. Presses before playback starts and held-key auto-repeats are ignored. After the entire clip plays, the participant answers four yes/no questions:

| Question | Definition shown | Boxes and rating |
|---|---|---|
| Captions or subtitles | Added text that writes out or translates speech or sounds. Titles and name labels are not captions. | yes |
| Other added text | Any other text added in editing: titles, title cards, name labels, explanatory text. | yes |
| Logos or watermarks | Branding added on top: a graphic logo or emblem, a channel name or @handle written as text, a stock-footage watermark. | yes |
| Writing in the scene | "Is there readable writing in the scene itself, such as on signs, clothing or products?" | no |

Writing and logos physically in the filmed scene never count as added. Participants are told to ignore arrows, circles and similar drawn marks. These definitions match what the pipeline was asked to detect. For each Yes to one of the first three, the participant draws at least one box and gives one overall distraction rating, from **1 — Not at all** to **5 — Extremely**. Presence is separate from distraction: an addition can be present and rated 1. The captions drawing opens on the frame of the first Space press when there was one; every other category opens at the clip start. Undo removes the last box; Clear removes the current category's boxes.

## Files and deployment

```
video_rating_pilot/
  config.json              # expfactory run assets, estimated time: 12 minutes
  stimuli.js               # selects the study manifest; script-relative asset base
  consent.js               # Stanford IRB protocol 79011 consent text, verbatim
  study/pool.json          # served study manifest: clip IDs, sources, durations; no labels
  study/lists.json         # 100 fixed sets of 16 test clips
  study/practice.json      # the five confirmed practice clips, answers, feedback, example frames
  pool.json, lists.json    # CC BY test fixture manifest and its eight lists
  pool.js                  # manifest/list validation and set assignment
  helpers.js               # box geometry, frame sizing, escaping, desktop eligibility, inactivity limits and timer, viewing record
  plugin-video-rating.js   # playback keys, the four questions, box annotation, step countdowns
  experiment.js            # loading, consent, instructions, practices, inactivity endings
  style.css
  CREDITS.md               # CC BY and CC0 attribution for the fixture media
  media/                   # fixture only: CC BY excerpts, CC0 animations, CC0 example frame
scripts/build-study-pool.js # study manifest + private group file and label key
scripts/build-lists.js      # seeded set generation with per-group counts; no dependencies
tests/video_rating_pilot.test.js # Node behavioral tests
tests/browser-flow.js      # browser interaction/data assertions
visual_search_prototype/   # separate local annotated-object search demo; see its README.md
event_boundary_pilot/      # event boundary judgements on clips with and without a proposed transition; see its README.md
```

The deploy template loads the jsPsych assets in `config.json`, constructs its instance, calls `video_rating_pilot_init()` and runs `video_rating_pilot_experiment`. The first trial checks the window, loads and validates the manifest and set files named in `stimuli.js`, then appends the timeline. Loading failures offer Retry. Files resolve relative to `stimuli.js`, including on battery pages.

Desktop or laptop use with a keyboard is required. The first trial blocks windows smaller than **1000 × 520 CSS pixels** and devices without a fine pointer, reports the current window size, and asks participants to maximize the window or zoom out, then click Retry. Drawing uses pointer events.

The first trial chooses one **16:9 video frame** from the viewport and keeps it for the whole session. `videoRatingPilot.frameWidth()` takes the largest multiple of 16 pixels that leaves 520 px of width for margins and questions and 220 px of height for the heading, status and buttons, between **480 × 270** and **656 × 369**. The chosen size is recorded as `video_frame_width` and `video_frame_height`. Other aspect ratios are letterboxed; the drawing surface covers only the picture, and normalized coordinates exclude the bars. No response screen scrolls. The consent text is the one exception: it scrolls inside its own box, and the confirmations and buttons stay visible below it.

`window.dataSync()` is called, when provided, after consent, after each practice clip and after each test clip but the last. The experiment ends by itself after the last clip; the normal deploy completion flow then submits the final dataset, which holds that clip's answers, and handles study completion. A complete session makes **22 saves**: 1 after consent, 5 in practice, 15 in the test and the final one. This experiment does not initialize another jsPsych instance, redirect participants or call Prolific APIs.

Inactivity limits live together in `videoRatingPilotLimits` in `helpers.js` (seconds, apart from `timedOutVideos`). A ready clip allows 30 seconds to press Play; after playback, the four questions allow 60 seconds; each requested category's boxes and distraction rating allow another 60 seconds. A visible countdown shows the remaining time for the current video step. Loading, buffering, annotation seeking and media errors do not consume that allowance. A video timeout saves entered answers, completed boxes and any selected rating, records the step, and advances to the next clip, skipping practice feedback for that clip. Unanswered questions and unselected ratings stay null.

Consent allows ten minutes. Each instruction page, practice feedback page, test intro and fixture credits page allows two minutes, with a warning during the last 30 seconds. Navigating to a different instruction page starts that page's allowance. A non-video timeout, or a third timed-out video across practice and test, ends participation on a page asking the participant to return their Prolific submission; the study cannot then be completed. A consent timeout, like declining, shows that page without recording or uploading anything, so no data reaches the server before consent.

After consent, the inactivity page records the ending and calls the deploy server's `dataSync()` **without finishing its jsPsych trial**. In the [deploy serve template](https://github.com/expfactory/expfactory-deploy/blob/main/expfactory_deploy/templates/experiments/jspsych_deploy.html), `dataSync()` posts status `started`, whereas `onFinish()` posts status `finished` and exposes the next-experiment button. Keeping the terminal trial open avoids that completion path, including any Prolific completion page. This requires deploy's existing `window.dataSync` integration; a standalone preview without it records locally only.

**Deployment migration:** the experiment was renamed from `caption_check` to `video_rating_pilot` (display name **Video Rating Pilot**). The folder, config `exp_id` and deploy globals must agree.

### Consent

The first screen shows the Stanford IRB protocol 79011 online consent text word for word (`consent.js`). The page only adds paragraph breaks and bold section labels. The study cannot start until the participant ticks both "I confirm that I am between 18 and 50 years of age" and "I have read this form and I agree to participate in this research". "I do not agree" replaces the page with a message and never finishes the trial, so no data is recorded or synced. The survey itself states no pay; the consent text and the Prolific study description carry it.

## Study manifest and media hosting

`stimuli.js` points deploys at `study/pool.json` and `study/lists.json`. The manifest's `base_url` is the **one media address**: every clip and example frame path in it is relative to that address.

```json
{
  "pool_id": "overlay-validation-v1",
  "base_url": "https://storage.googleapis.com/dbp-survey-media-b50153f8/",
  "practice_status": "confirmed by the study owner on 2026-12-08: ...",
  "practice_ids": ["CzgwZ7wTDAk_part_00000000", "..."],
  "example_frames": [{"id": "captions", "image_url": "frames/example-1.jpg", "caption": "..."}],
  "clips": [
    {"clip_id": "...", "source_id": "...", "channel_id": "...", "duration": 12.0, "video_url": "clips/<clip_id>.mp4"}
  ]
}
```

**The manifest is prediction-free.** `validatePool` accepts only these clip fields: `clip_id`, `source_id`, `channel_id`, `duration`, `video_url`, plus optional `license`, `attribution`, `source_title`, `channel` and `source_url`. Only practice clips may add `expected_presence` and `feedback`, and they must give both for all four questions. Any other clip field, such as `predicted_labels`, a group or a stored website field, is rejected. Served file names are clip IDs, which reveal no label or group. Example frame `id`s are `captions`, `other_text`, `logos`, `logos_text` and `scene_text`; the logos page shows the last two logo frames side by side.

`base_url` resolves relative to the manifest URL, and each media path resolves against it. Relative paths and public HTTP(S) URLs are accepted. Credentials, query strings (including signed URLs), fragments and other schemes are rejected. Media must be browser-playable H.264/AAC MP4 served with byte-range support, because annotation seeks frames; cross-origin media must allow GET and HEAD from the deploy origin. A media failure offers Retry or Continue without rating and stays unknown in the data.

The study bucket is `gs://dbp-survey-media-b50153f8` (project `hs-dbp-stimulus-browser`, us-west1, standard class, uniform bucket-level access). It holds only this study's 313 clips under `clips/` and five example frames under `frames/`. Anyone may read a file by its exact name (`allUsers` has `roles/storage.legacyObjectReader`), but listing the bucket is refused. CORS allows GET and HEAD from any origin and exposes `Content-Range`, `Accept-Ranges`, `Content-Length` and `Content-Type`. The clips are H.264 High/yuv420p with AAC audio, re-encoded with `+faststart` from the exact files the pipeline labeled (their SHA-256 matched the pipeline's record). The website's own copies are AV1, which some browsers cannot play.

**Do not commit dataset media.** Only CC BY or CC0 media may be in this repository. The committed fixture under `media/` contains 20 CC BY excerpts, two CC0 animations and one CC0 frame, credited in [CREDITS.md](video_rating_pilot/CREDITS.md). The fixture keeps its own manifest (`pool.json`) and lists, and the tests use it.

## Building the study pool and sets

Groups come from the pipeline's labels and are kept out of the repository:

| Group | Definition | Clips | Per set | Average uses per clip in 100 sets |
|---|---|---|---|---|
| A | Pipeline flags captions | 19 | 2 | 10.5 |
| B | Pipeline flags a logo, watermark or other added text, no captions | 109 | 5 | 4.6 |
| C | Pipeline flags nothing added | 150 | 7 | 4.7 |
| D | Website "Overlaid text or logos" = yes, source not in the pipeline pool | 30 | 2 | 6.7 |

The five practice clips come out of groups A to C (one from A, three from B, one from C). The 17 clips the pipeline failed on are excluded. Group D was drawn with seed `overlay-validation-group-d-v1` from the 2026-10-12 local index copy: flagged clips of 10 to 15 s, one clip per source, sources not in the pipeline pool, and playable on the website. Within each group, use counts differ by at most one (A 10 to 11, B and C 4 to 5, D 6 to 7).

```sh
node scripts/build-study-pool.js --pipeline pool.csv --extra group-d.csv --website website-fields.csv \
  --practice video_rating_pilot/study/practice.json --pool-id overlay-validation-v1 \
  --base-url https://storage.googleapis.com/dbp-survey-media-b50153f8/ \
  --manifest video_rating_pilot/study/pool.json --groups PRIVATE/groups.csv --key PRIVATE/label-key.csv
node scripts/build-lists.js video_rating_pilot/study/pool.json video_rating_pilot/study/lists.json \
  --groups PRIVATE/groups.csv --group-counts A=2,B=5,C=7,D=2 --list-count 100 --seed overlay-v1
node --test
```

`build-study-pool.js` reads the pipeline CSV (only `processing_status=complete` rows), the group D clips (`clip_id,source_id,channel_id,duration`) and the website fields for every clip (`clip_id,on_screen_text_present,added_text_or_watermark_present`). It writes three files. The manifest carries no labels. The group file has `clip_id,group`. The **label key** has each clip's group, the pipeline's eight labels and method, and the two website fields. The website stores only Yes, so `false` there means "no or never checked". Keep the group file and the label key private (they live in `firstmate/data/dbsurveys-pipeline-validation/`), and join the key to responses by `clip_id` at analysis time.

`build-lists.js` takes per-group counts with `--groups` and `--group-counts`. Without them, it treats every main clip as one group of `--main-count` clips, which is how the fixture's eight lists are built. Each set fills its group slots in turn, picking the least-used clip in that group with a distinct source, then the channel least seen in the set, then a seeded random tie-break. It then shuffles the set's order. The same inputs and seed give identical output. The builder fails rather than shrinking a set when a group lacks distinct sources. Runtime validation also rejects missing clips, repeated sources, stale pool IDs, wrong lengths and practice clips in sets. The bundle records only clip IDs. A determined reader who counts how often each clip appears across all 100 public sets could tell that caption-flagged clips appear about twice as often; nobody sees that during a session.

### Assigning sets

The host passes `group_index` in `window.efVars`. dbdeploy gives each new participant the least occupied list; an Experiment Factory study collection numbers its Prolific participants in turn. When `group_index` is a non-negative integer, the set is `group_index % 100` (`assignment_mode` `deploy_group_index`), so either host spreads participants over the sets. Otherwise the set is chosen by a stable FNV-1a hash of `PROLIFIC_PID` (or legacy `PROLIFIC_ID`) modulo the set count (`participant_hash`). With neither, a preview chooses a random set (`preview_random`). `PROLIFIC_PID`, `STUDY_ID` and `SESSION_ID` are read from the URL when present and recorded as null otherwise. Keep `lists.json` unchanged during a study.

### Practice

Five real clips, confirmed by the study owner on 2026-12-08, replace the synthetic animations. Each completed practice is followed by left-aligned feedback cards with explicit “✓ Match” or “✗ Mismatch” labels. The cards show the participant's answer, the correct answer and the reason for each of the four questions, and report Space presses (and D after the second practice). Practice answer correctness is recorded and never excludes a participant; the inactivity limits still apply.

1. `CzgwZ7wTDAk_part_00000000`: clear captions.
2. `aGdvY4AKiPU_part_00000005`: a graphic logo in a corner.
3. `-Jj5MTtfJfQ_part_00000007`: a channel name as a text watermark ("SCI"), plus writing on bottles in the scene.
4. `e3q2p6El5NA_part_00000001`: added ingredient labels (other added text).
5. `cuDw4iX8wYw_part_00000001`: the trap. Nothing is added, but a mustard tin and signs carry writing in the scene.

The instructions' example frames come from these five clips, so no test clip is shown beforehand. To swap a practice clip, edit `study/practice.json` (clip ID, answers, feedback, example frame time), upload its clip and frame, and rebuild the pool and sets.

## Timing and verification

Normal-speed browser measurements of the earlier three-question version took a mean of **30.85 s per trial** on a 15.97 s clip, about 15 s beyond playback for answering and annotating. Allowing about 2 s more for the scene-writing question, a test trial on the study's 12.19 s mean clip takes about 29 s, and 16 trials about 7.8 minutes. The five practices (61 s of video plus answers and feedback) take about 4 minutes, and consent and eight instruction pages about 1.5 minutes. That earlier scripted estimate came to about 13 minutes against the advertised 12. On 2026-12-11, the study owner completed a full preview session (consent, instructions, 5 practice clips, 16 test clips) on the deploy site at the merged version `13c576e`, before the time limits were added, and it took about 12 minutes. That run is the human-timed preview required by step 4 of the launch checklist, so **the advertised 12 minutes stands**. This timed run by the study owner preceded launch. At launch, one place opens first, and the rest open only after that person's answers have been looked at.

`node --test` exercises the grouped and ungrouped set builder, the study pool builder, the prediction-free manifest contract, the committed study files, set assignment by group index, ID hash and random, the consent text and order, the timeline's definitions, example frames and practice feedback, deploy initialization, the desktop gate, frame sizing, letterbox geometry, the step timer, the three-timeout session ending and timed-out practice scoring. `tests/browser-flow.js` defines `runVideoRatingBrowserTests()` for Chrome on a page loading the experiment scripts. It uses real playback, seeking, forms, keyboard and pointer events. It covers consent (both boxes required, decline records nothing), Space and D timestamps, the four questions (scene writing gets no boxes or rating), the annotation frame rules, boxes, undo, normalized coordinates and media errors.

Local verification on 2026-12-08 passed 18 Node tests and 43 browser assertions. The bootstrap page had no doctype, as on deploy (`document.compatMode` `BackCompat`), and loaded the deploy server's jsPsych 7.3.1 assets. Complete runs at viewports of 1000 × 520, 1366 × 640, 1280 × 690, 1280 × 590 and 1920 × 970 played every clip from the study bucket. Each run went through consent, all instruction pages, five full practices with feedback and the first test clip in full, and skipped to the end of the other 15. Every screen was checked for page and wrapper scrolling, and none scrolled. Annotation seeks succeeded on bucket media, there were no media errors, `dataSync` was called 16 times, and the data held the consent fields and no predictions. One run with `window.efVars.group_index` set to 41 received set 42 (`deploy_group_index`). Plain `curl` without credentials got 206 with `Content-Range` and CORS headers for a byte-range request, and an anonymous bucket listing was refused (403). Proof stays outside this repository.

`runVideoRatingTimeoutBrowserTests()` in the same browser test file covers Play, partial question and each category timeout, excluded media time, each screen warning and ending (a consent timeout records and uploads nothing), instruction-page reset, three strikes across practice/test, no completion on inactivity, and the end without a button. It advances a test clock for the long waits and uses shorter configured Play limits for the three-video integration run. `runVideoRatingFeedbackBrowserTests()` checks all five real practice pages for readable mixed answers and no scrolling, including the warning, at the current viewport. `runVideoRatingExampleBrowserTests()` checks instruction pages 3–6 at the current viewport: examples keep their 16:9 picture with `contain` and are never smaller than the earlier 400 px single and 256 px paired sizes, paired examples sit side by side, examples sit below the text (a single example stays beside the text, at 400 px, in windows under 575 px tall), and no page scrolls with the warning shown.

On 2026-12-11, the timeout changes passed 21 Node tests, 43 existing browser assertions, the timeout browser suite, and all five feedback layout checks at 1000 × 520. A live study-bucket run at that size went through consent and all instruction pages, played five practices and the first test clip in full, then sought the remaining 15 clips to their ends and reached Finish. All clips loaded without media errors or timeouts, and every visited response screen fit without scrolling. The deploy template’s actual `generatePostData()` and `dataSync()` functions were evaluated with AJAX captured locally: three video timeouts posted `started` with an `inactivity_end` record and never invoked the completion callback or rendered its completion UI. The server’s `Results.process_exp_data` and `Results.post` confirm that only `finished` requests become completed results.

For local browser verification, serve a bootstrap page without a doctype that loads jsPsych 7 and the three plugins in `config.json`, loads the experiment scripts in config order, then initializes as deploy does. Use a range-capable local server.

## Recorded data

All rows carry `pool_id`, `list_id`, `list_seed`, `assignment_mode`, `group_index`, `main_count`, `actual_sample_size`, `video_frame_width`, `video_frame_height`, `consent_given`, `consent_time` (ISO 8601) and `PROLIFIC_PID`, `STUDY_ID`, `SESSION_ID` (null when absent). The `consent` row adds `consent_age_18_to_50`, `consent_agreed`, `consent_protocol` (`IRB-79011`) and `rt`. Each `video_rating` trial includes:

- `exp_stage` (`practice` or `test`), `clip_id`, `source_id`, `channel_id`, `manifest_duration`, `list_position` (1 to 16 for test clips, null for practice), `license`, `attribution`, and `expected_presence` (null for test clips). No prediction or label is recorded; join the private label key by `clip_id`.
- `presence`: `captions`, `other_text`, `logos`, `scene_text`, each true or false; null for unanswered questions on timeout, or all null when media fails and the participant skips.
- `distraction`: `captions`, `other_text`, `logos` with ratings 1 to 5 for present categories, null otherwise or when a video timeout came before the rating. Writing in the scene has no rating.
- `boxes`: an array of `{x, y, width, height, video_time, category, rating}`. Coordinates are fractions of the video picture (excluding letterbox bars), top-left origin; `video_time` is the paused timestamp in seconds. An empty array is expected when nothing was annotated or media failed.
- `notice_times` and `distracting_times`: every Space and D press during playback as the video's `currentTime` in seconds, in press order; `notice_rts_ms` and `distracting_rts_ms` give each press's milliseconds since playback started. No press is an empty list, not a No answer.
- `annotation_frame_source`: `first_notice`, `clip_start`, or null when captions were not answered present.
- `video_timeout_step`: null on normal completion or media-error skip; otherwise `ready`, `presence`, `annotation_captions`, `annotation_other_text` or `annotation_logos`. A timeout ends that video immediately; partial boxes may have a null `rating`.
- `rt`, `playback_start_rt_ms`, `presence_rt_ms`, `annotation_rt_ms` in milliseconds; `video_duration` in seconds, intrinsic `video_width`, `video_height`, `played_through`, and `media_error` (null on success).
- How the clip was watched (`event_boundary_pilot` records the same fields), recorded only: nothing the participant sees depends on it, and no answer is excluded for it. `hidden_count` and `hidden_ms` say how often and for how long the page was hidden (another tab or a minimized window) between the start and end of play. `hidden_clip_seconds` is how much of the clip passed meanwhile: Chrome pauses a silent clip in a hidden page but plays on one with sound. `window_unfocused` is true if the browser window lacked focus at any time during play. `playback_rates` lists the speeds in order (`[1]` normally) and `playback_rate_changed` is true if it was ever other than 1. These are null when the clip never started to play, and add up over retries. `window_width_at_start` and `window_height_at_start` are the window's inner size in CSS pixels when the clip starts, and `smallest_window_width` and `smallest_window_height` the smallest of each from then until the row is finished, answering included: the frame keeps its size, so a smaller window can push part of the picture or the buttons off the screen. `pixel_ratio_at_start` is `devicePixelRatio`, and `pixel_ratio_changed` is true if it changed in that time, as zooming does. These are null too when the clip never started. `retry_count` and `earlier_errors` list the errors before each retry; `media_error` still holds only the final one.
- `muted_at_start`, `volume_at_start` and `sound_changed`: the player's own sound setting when play began, and whether it changed during play. They cannot show whether the sound was heard: a muted tab or computer leaves no trace. Null when the clip never started.

All recorded rows also carry the session summary: `timed_out_video_count`, `ended_early` (boolean), and `early_end_reason` (null unless ended early). These summary properties are updated across all rows. The terminal `inactivity_end` row records `early_end_reason` as `video_timeout_limit`, `instructions_timeout`, `practice_feedback_timeout`, `test_intro_timeout`, or `credits_timeout`. For screen timeouts it also records `timed_out_screen` and the one-based `instruction_page` (null on other screens). The `end` row is written without a click, just before the experiment ends. A normal session has `ended_early: false` and `early_end_reason: null`, even if one or two videos timed out.

Practice trials also record `practice_correct` (all four answers right) and `practice_question_correct` (per question), both null on media failure. After a timeout, each unanswered question in `practice_question_correct` is null, and `practice_correct` is null. Keep participant records out of this public repository.

## Launch checklist

Already done: the study bucket is created and filled, the practice answers are confirmed and the consent text is in place. Stanford IRB protocol **79011** requires **US participants only, ages 18 to 50, fluent English**. **Before a run starts, confirm the protocol's current approval period.** Pay is **$1.60 base plus a $0.80 completion bonus ($2.40 total, $12/hour for 12 minutes)**, with the bonus stated in the Prolific study description. Paid runs of both studies use dbdeploy; the commands for each step are in its runbook (`docs/deploy-cloud-run.md` and `docs/prolific.md` in the dbdeploy repository). Experiment Factory is not for paid runs of these studies, because a reload there replaces the earlier answers and is not marked in the results. For `video_rating_pilot`, in order:

1. Merge this change to `main`.
2. Create the study on dbdeploy at the merged commit, with **100 lists**, reward **160** (cents), completion bonus **80** (cents), estimated time **12** minutes and, for the first run, **one place**.
3. Create the Prolific draft, open to the public with filters **located in the US, ages 18 to 50, fluent English, desktop only**, and put the $0.80 completion bonus in the study description. Include: “Steps are timed; if the study is left idle, it ends and cannot be completed.”
4. Preview the study from dbdeploy end to end: consent, instructions, practices, all 16 test clips, completion and data upload. **Hard stop:** do not publish until a person has completed all 16 test clips at a normal pace and recorded the session length. The study owner's timed run on 2026-12-11 (about 12 minutes; see [Timing and verification](#timing-and-verification)) meets this hard stop; after any later change, still preview the deployed version end to end before publishing. If a session takes longer than 12 minutes, publishing waits for the study owner to choose between (a) advertising the measured time and raising the base so it stays at or above $8/hour, or (b) reducing the test clips and rebuilding the sets. At $8/hour the base must be at least **$1.74 for 13 minutes** and **$1.87 for 14 minutes** (reward 174 or 187 cents).
5. Publish the one place, export that person's session and look at their answers. Only then add the remaining 99 places to the same study, for **100 places** in total counting the first person; do not register a second study for them.
6. Approve the submissions and pay the $0.80 completion bonus with `dbdeploy bonus prepare` and `dbdeploy bonus pay`.
7. Download the results with `dbdeploy export`.

## Synthetic media provenance

`media/caption.mp4` and `media/no-caption.mp4` are original four-second, silent FFmpeg test-pattern animations (640×360, 24 fps, H.264/YUV420p, fast-start) used only by the fixture and the browser tests. The captioned one adds “The colors are moving.” after one second. Both contain a technical timecode, which counts as other added text; neither has a logo. They and `media/example-fixture.jpg`, a frame of the captioned one, are dedicated to [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/).

## Offline overlay validation analysis

Use `python3 -m analysis --export /private/study-export --label-key /private/label-key.csv --out /private/results` after collection. The standard-library Python package supports dbdeploy exports and Experiment Factory result JSON, audits exclusions and repeats, and writes CSV tables plus a readable report. Keep all inputs and generated results outside this public repository. See [analysis/README.md](analysis/README.md) for the mapping, majority rule, confidence intervals, quality indicators, unmeasurable labels and synthetic test command.

## Event boundary pilot

`event_boundary_pilot` is a second jsPsych experiment for the same hosts. Participants watch silent three-second clips: about half hold a transition proposed by a pixel-based cut detector, and half come from stretches where it proposed none. For each clip they judge whether an event boundary happened in it. The result is a window-level association between proposed transitions and boundary judgements in these sampled clips, not a measure of the detector's accuracy. The trial builder (`scripts/event_boundary_trials.py`) turns the private proposals and videos into clips, a manifest and fixed lists, served from one configurable address, plus a private key of what each neutral trial ID shows; none of it is kept in this repository. `python3 -m analysis.event_boundary` scores the export, with the difference in yes rates as its primary measure. See [event_boundary_pilot/README.md](event_boundary_pilot/README.md).
