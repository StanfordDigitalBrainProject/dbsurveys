# Visual search prototype

A local browser task demonstrating annotated-object search. It leaves `video_rating_pilot` unchanged and reuses its picture-coordinate helper, elapsed-time timer, and 30/60/60-second ready/response/annotation limits. This is a reaction prototype, not a recruitment or deployment configuration.

From the repository root:

```sh
python3 visual_search_prototype/serve.py
```

Open <http://127.0.0.1:8765/visual_search_prototype/>. No install or external JavaScript service is needed. The public demo references the existing `video_rating_pilot/media/caption.mp4` CC0 animation; no media is copied. Its subtitle box and onset were hand-inspected and are approximate. Attribution/licence: [existing credits](../video_rating_pilot/CREDITS.md#practice-videos). It intentionally uses a synthetic subtitle target rather than a dataset object.

The private demo has been prepared **outside this repository**. Run:

```sh
python3 visual_search_prototype/serve.py --private-dir /Users/lobennett/firstmate/data/dbsurveys-visual-search-prototype/private-demo
```

Open <http://127.0.0.1:8765/visual_search_prototype/?annotations=/private-demo/annotations.json>. The server binds only to loopback. The private directory contains `original.mp4`, `annotations.json`, and a provenance note. The crop is only the Original panel (760×428 at x=32,y=58); no audio. Cut times, knife visibility, and rough object boxes were hand-derived from the composite, **not** from Hyunwoo's original annotations. Static boxes ignore within-shot motion; bowl correspondences are uncertain and bowls are excluded from targets. The private example is suitable for inspecting the task, not measuring accuracy. Do not commit its media, frames or annotations.

Any annotation URL can be supplied with `?annotations=<url>` (URL-encode it when needed); media URLs resolve relative to that JSON. Other origins must allow CORS. The private mount is optional and never enabled by the default command. For real inputs see the one-page [annotation contract](ANNOTATIONS.md): shot times, reviewed identities, cue labels, visibility, and frame/interval boxes are the minimum. Mask RLE/polygons may be kept, but scoring currently uses their bounding boxes.

The participant reads a word cue, starts the video, presses Space on first notice, then clicks the frozen frame. Freezing at the key press avoids requiring a second moving-target response. If no key was pressed, Target absent becomes available after the full clip. One present and one absent practice trial (when available) have feedback; the generated block has none. Trial order is deterministic for reproducible demos. A target present at time zero is allowed if it disappears later; its onset is zero. Objects visible over the whole clip are skipped, generic labels are skipped, and each merged physical identity yields one present trial.

Download results at the end; nothing is sent or persisted automatically. JSON includes trial/annotation snapshot, practice flag, key video time and wall time, normalized click and frozen video time, media errors/timeouts, settings, and scores. Keep this file before closing the tab. Present correctness requires a key during visibility and a click within a visible box plus tolerance. RT is key video time minus the first annotated visibility onset (ms); wall-clock RT is also retained. Media errors and timeouts are marked unscorable, distinct from absent answers. Loading/buffering has a separate playback deadline of clip duration + 30 s; ready=30 s, frozen click=60 s, post-playback absent response=60 s. A stalled load cannot hang the task indefinitely.

Open design choices/defaults (edit `defaults` in `core.mjs` or `settings` in the annotation file):

| Choice | Current default |
|---|---|
| Cue | Plain word label; no image cue. |
| Response | Space freezes, then one click; absent button after playback. |
| Spatial tolerance | 0.025 of each picture dimension beyond the box. No temporal grace. |
| Absent share | 0.25 of generated trials; demo inputs override to 0.5 so absent trials appear in tiny sets. Rounded count = present × share / (1 − share), so small sets can differ. Practice is extra. |
| Generic labels | object, food piece, person, container; configurable replacement list. |
| Identity merge | Same-label unique best boundary-box IoU >= 0.25; reviewed stable IDs override. Review cross-cut matches before research use. |

No segmentation/caption models, recruitment, consent flow, deployment, or data collection backend are included.

```sh
node --test visual_search_prototype/core.test.mjs
node visual_search_prototype/cli.mjs trials visual_search_prototype/demo.json
node visual_search_prototype/cli.mjs score /path/to/visual-search-results.json
```

`trials` emits merged targets and absent trials; an optional third JSON file overrides settings. `score` recomputes scores from downloaded raw responses without playing media. Tests cover cut identity merging, exclusion rules, absent labels, visibility timing, tolerance, misses, and false alarms on synthetic data.
