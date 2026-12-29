# Overlay validation analysis

The event boundary pilot has its own scorer, `python3 -m analysis.event_boundary`; see [event_boundary_pilot/README.md](../event_boundary_pilot/README.md#scoring).

Run from the repository root with Python 3.10 or newer. No packages need installing:

```sh
python3 -m analysis --export /private/study-export \
  --label-key /private/label-key.csv --out /private/overlay-results
```

`--out` must be new or empty. Keep exports, the label key and results **outside this public repository**. Outputs contain private answers and clip identifiers. No private input path is hard-coded, no network access occurs, and `restricted/` is never read. The script does not change the experiment. Run synthetic tests with `python3 -m unittest discover -s tests -p 'test_analysis.py'`; the existing experiment tests remain `node --test`.

For a sensitivity analysis that retains completed answers from otherwise eligible unfinished sessions, run the same command with `--include-partial` and a different output directory. Compare coverage and error rates; do not mix the two folders.

## Inputs

The preferred input is a dbdeploy version-1 export directory. It reads only `results.jsonl` and `unfinished.jsonl`, including empty unfinished sessions with no saves. Each session has `session`, `finished`, `started_at`, `finished_at`, `freed_reason`, `page_loads`, `list_index`, `save_received_at`, and `trialdata` as documented by dbdeploy. `manifest.json` is checked for format version when present. A single JSONL file also works, but supply the whole directory to audit unfinished sessions. No raw/restricted files are needed. dbdeploy already selects one save for each participant: the first final save or, without one, a progress save.

The secondary input is Experiment Factory JSON: a session object, a list of session objects, a `{"results": [...]}` wrapper, or a directory of top-level `.json`/`.jsonl` files. Its `data` may be an object or a Python-repr string containing `trialdata` as a JSON string. Decoding uses `json.loads` and `ast.literal_eval`, never `eval`. `trialdata` must decode to a list of jsPsych trial objects. Serialized `presence`, `distraction`, `boxes` and practice response objects are also accepted.

For EF, `status: "finished"`/`"completed"` or a recorded `trial_id: "end"` (the experiment's final row) identifies completion when `finished` is absent. Earlier `trial_id: "finish"` wrappers are accepted too. Other sessions are unfinished. Identity comes from `session` (dbdeploy) or `PROLIFIC_PID` at the session, payload or trial level (EF). Missing identity fails explicitly: upload/result IDs cannot safely deduplicate people. All output participant IDs are deterministic SHA-256 pseudonyms of that identity with an analysis-specific prefix. Raw Prolific identifiers and other raw trial/session metadata are not copied. This is pseudonymization, not a claim of anonymization. The same person across dbdeploy and EF has different source identities; analyze those exports separately.

The UTF-8 CSV label key requires `clip_id` and these columns:

```
caption_present,watermark_present,other_added_text_present,added_text_present,
added_logo_present,any_added_overlay_present,scene_text_present,scene_logo_present,
website_on_screen_text_present,website_added_text_or_watermark_present
```

`group` is optional and retained for coverage review. Other columns are ignored. Values accept true/false, yes/no and 1/0 (case-insensitive); empty is unknown. Missing required columns, malformed nonempty booleans, or empty/duplicate clip IDs fail rather than silently changing the denominators. Unlabeled group-D pipeline fields should be blank, not false. Unknowns remain unknown in logical unions unless another component is true. Website false/blank values never enter miss estimates.

## Inclusion and repeats

The audit retains all `trial_id: "video_rating"` rows, including practice and excluded rows. Only `exp_stage: "test"` rows can score. Screen trials do not become clip answers, but their inactivity and timing records affect session quality and inclusion.

1. Group exported records by stable participant identity. Select the earliest final snapshot; if none is final, select the latest progress snapshot. Use `finished_at`, then `save_received_at`, then browser `dateTime`, with export order as the fallback/tie-breaker. Repeated records/snapshots are never pooled. A previously final but excluded snapshot does not get replaced by a later favorable result.
2. Exclude freed sessions and all sessions with `ended_early`, a nonempty `early_end_reason`, or an `inactivity_end` record. Exclude unfinished sessions by default. `--include-partial` admits their valid completed trials but never overrides a freed/inactivity exclusion. A final save is not evidence of uninterrupted playback or complete answers.
3. Exclude practice, unknown stages, missing clip IDs, any `video_timeout_step` (including annotation timeouts), any `media_error`, `played_through` not true, or any missing answer among the four presence questions. Within the selected snapshot, retain the first eligible test answer per participant and clip, excluding later repeats. Reloading the page starts the study over, so the final save of someone who reloaded partway holds, and the scorer counts, their second viewing of the clips they had already seen. An unfinished session is likewise represented by one save, which holds the answers of one page load only, with or without `--include-partial`. The first viewings are in the server's raw export (`dbdeploy export --raw`). This holds for dbdeploy, which keeps every save; Experiment Factory overwrites the earlier progress save, so its results do not hold them. Thus a failed first attempt can be followed by a valid attempt, but multiple valid answers never give one person multiple votes. Presence answers are accepted as true/false, yes/no or 1/0; missing never becomes No.
4. Practice accuracy is a quality indicator, **never** a participant exclusion. One or two timed-out videos do not exclude a participant's other valid trials. Missing/invalid distraction ratings or individual boxes do not invalidate otherwise complete presence answers; their own denominators and validation flags remain visible.

`answers.csv` has the primary `exclusion_reason` (snapshot/session before trial before repeat), and the independent `trial_exclusion_reason` so a session-level exclusion does not hide an individual timeout. `snapshots.csv` lists every exported snapshot and selection decision. `participants.csv` uses the selected snapshot only. These tables permit review without going back to raw identifiers.

## Mapping

The single authoritative mapping table is `MAPPINGS` in `scoring.py`. Logical OR combines categories **within each participant first**; majority voting then combines participants. Taking a union of category majorities would give different, incorrect results.

| Reported label | Pipeline field(s) | Survey answer |
| --- | --- | --- |
| `caption_present` | same | captions |
| `other_added_text_present` | same | other_text |
| `scene_text_present` | same | scene_text |
| `watermark_present_or_added_logo_present` | watermark_present OR added_logo_present | logos |
| `any_added_overlay_present` | same | captions OR other_text OR logos |
| `website_added_text_or_watermark_present` | same | captions OR other_text OR logos; false alarms only |
| `website_on_screen_text_present` | same | confirmed text from captions OR other_text OR scene_text; see ambiguity below; false alarms only |
| `added_text_present` | unscored | cannot distinguish text branding from graphic branding in logos |
| `scene_logo_present` | unscored | no separate physical-logo question |

The combined logo/watermark result must never be represented as accuracy for either individual pipeline label. Together with the two explicitly unscored rows, this accounts for all eight new-pipeline labels.

For website on-screen text, captions, other text or scene writing establishes Yes. If all three are No and logos is No, the answer is No. If those three are No and logos is Yes, it is **unknown**: branding could be textual or graphic. Unknown votes count toward the full majority threshold. This gives a conservative partial identification of that field rather than pretending to know the form of branding. Its accuracy denominators can consequently have greater missingness; report that limitation alongside its false alarms.

## Scoring and uncertainty

Each eligible participant supplies at most one vote per clip. A strict majority (more than half of **all** eligible answers for that clip) establishes human Yes or human No. Ties, unresolved unknowns and no-rating clips have no majority and enter neither accuracy denominator. One rater can decide a clip; `low_coverage` flags fewer than three raters. No minimum-coverage exclusion is silently applied.

Per clip/label, `agreement.csv` reports `rater_n`, `yes_n`, `no_n`, `unknown_n`, the human Yes proportion `yes_n / (yes_n + no_n)`, its 95% Wilson interval, the majority, majority status and two raw agreement summaries:

- `raw_agreement_proportion = max(yes_n, no_n) / (yes_n + no_n)`; a determinate tie gives 0.5.
- `pairwise_agreement = [yes_n(yes_n−1) + no_n(no_n−1)] / [n(n−1)]`, for `n = yes_n + no_n >= 2`. This is pairwise agreement, not a chance-adjusted kappa.

For resolved clips with known pipeline predictions, `scores.csv` reports:

- Confirmation: human-majority Yes among pipeline Yes clips.
- False alarms: human-majority No among pipeline Yes clips. Denominator `pipeline_yes_n`; the rate is 1 − confirmation.
- Misses: human-majority Yes among pipeline No clips. Denominator `pipeline_no_n`.

These are **prediction-conditioned** rates (false discovery/false omission), not conventional human-conditioned false-positive/false-negative rates. The two website rows have no miss count, miss denominator, miss rate or miss interval. Blanks are ambiguous; negatives are also unused for those fields. Unknown pipeline predictions, unrated clips, ties and unmatched clip IDs are explicitly counted rather than interpreted as correct. Missing rates/intervals are empty CSV cells and `NA` in the report, never zero.

All rate intervals are two-sided 95% Wilson score intervals, using `z=1.959963984540054`. For `p=k/n`, center is `(p + z²/(2n))/(1+z²/n)` and half-width is `z sqrt(p(1−p)/n + z²/(4n²))/(1+z²/n)`. Empty denominators produce no interval. Accuracy has one observation per clip, so clips with more raters do not receive greater weight. Raw agreement intervals use determinate participant answers within that clip. These are descriptive model-based intervals: repeated use of the same raters across clips, channels, uneven sampling and nonresponse are not modeled. They do not establish dataset-wide accuracy or prevalence. Inspect coverage, unknowns and the partial-session sensitivity result before making claims.

## Descriptive results and files

- `answers.csv`: wide per-participant/per-clip answer audit, snapshot/row provenance, presence, distraction, boxes, trial timing, viewing record, inclusion and reasons. `interruptions` lists `hidden`, `speed` and `retried`; it is empty in exports from before viewing was recorded, which means unknown. No score leaves an answer out for it. The window sizes and zoom are listed but are not interruptions. Repeats remain as excluded audit rows.
- `participants.csv`: practice question/trial accuracy with denominators, observed video timeouts and recorded `timed_out_video_count` (the larger is reported), count mismatches, media errors, page loads, completion time and included-trial count. Practice timeouts, playback errors and incomplete playback do not contribute accuracy. Practice scoring uses recorded `expected_presence`, falling back to `practice_question_correct`; it does not use the private pipeline key.
- `snapshots.csv`: every exported session snapshot, selection and session exclusion.
- `scores.csv`, `agreement.csv`, `coverage.csv`: accuracy, agreement and full label-key clip coverage. Unanswered key clips still appear. Unmatched answers remain available for descriptive results in `unmatched_clips.csv` but never enter accuracy scores.
- `ratings.csv`: per-clip and pooled category counts, mean, median and the full 1–5 distribution. Only Yes answers contribute ratings; No is not 0. Missing, nonintegral or out-of-range ratings are missing. Scene writing has no rating.
- `boxes.csv`: boxes from included trials, with validation flags, normalized coordinates, centroid, area fraction and video time. Invalid categories, missing/nonfinite coordinates, nonpositive dimensions, out-of-picture bounds or timestamps outside the clip are excluded from geometry summaries. One participant's several examples remain several boxes.
- `box_summary.csv`: per-clip and pooled category box/participant counts, mean centroid, median area/time and centroid counts in top/middle/bottom thirds. Summaries weight boxes equally and describe examples across frames; they do not score localization against the pipeline, which has no boxes.
- `unscored_labels.csv`: labels that the survey cannot measure and why.
- `report.md`: readable coverage, scoring, interrupted viewings, agreement, ratings, box locations and quality summary with limitations.
- `provenance.json`: analysis-method version, Python version, inclusion option, mapping, SHA-256 hashes of the input session files and label key. It omits raw identifiers and private paths. Preserve the code commit alongside this file for reproducibility.

Completion time prefers server `finished_at − started_at`; otherwise it uses the maximum jsPsych `time_elapsed` of a finished session in seconds. Browser timing can reset on reload; `page_loads` and `completion_time_source` make that visible. For unfinished sessions completion time is missing and `observed_elapsed_seconds` describes saved progress only. No practice, speed, timeout-count or box threshold is an undisclosed participant-quality exclusion.
