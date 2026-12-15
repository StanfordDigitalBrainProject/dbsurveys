# Visual search prototype

A local browser task demonstrating annotated-object search. It leaves `video_rating_pilot` unchanged and reuses its picture-coordinate helper, elapsed-time timer, and 30/60/60-second ready/response/annotation limits. This is a reaction prototype, not a recruitment or deployment configuration.

From the repository root:

```sh
python3 visual_search_prototype/serve.py
```

Open <http://127.0.0.1:8765/visual_search_prototype/>. No install or external JavaScript service is needed. The public demo references the existing `video_rating_pilot/media/caption.mp4` CC0 animation; no media is copied. Its subtitle box and onset were hand-inspected and are approximate. Attribution/licence: [existing credits](../video_rating_pilot/CREDITS.md#practice-videos). It intentionally uses a synthetic subtitle target rather than a dataset object.

The private demo has been prepared **outside this repository**. Run:

```sh
python3 visual_search_prototype/serve.py --private-dir /path/to/private-demo
```

Open <http://127.0.0.1:8765/visual_search_prototype/?annotations=/private-demo/annotations.json>. The server binds only to loopback. The private directory contains `original.mp4`, `annotations.json`, and a provenance note. The crop is only the Original panel (760×428 at x=32,y=58); no audio. Cut times, knife visibility, and rough object boxes were hand-derived from the composite, **not** from Hyunwoo's original annotations. Static boxes ignore within-shot motion; bowl correspondences are uncertain and bowls are excluded from targets. With the default `minOnset` the knife (visible from 0 s) is skipped, so the private demo runs as practice only (cloth present, spoon absent). The private example is suitable for inspecting the task, not measuring accuracy. Do not commit its media, frames or annotations.

Any annotation URL can be supplied with `?annotations=<url>` (URL-encode it when needed); media URLs resolve relative to that JSON. Other origins must allow CORS. The private mount is optional and never enabled by the default command. For real inputs see the one-page [annotation contract](ANNOTATIONS.md): shot times, reviewed identities, cue labels, visibility, and frame/interval boxes are the minimum. Mask RLE/polygons may be kept, but scoring currently uses their bounding boxes.

The participant reads a word cue, starts the video, presses Space on first notice, then clicks the frozen frame. Freezing at the key press avoids requiring a second moving-target response. If no key was pressed, Target absent becomes available after the full clip. The first present and first absent generated trial (when available) are held out as practice with feedback and never reappear in the main block, which has no feedback. If nothing is left after that, the session is practice-only (the bundled demo is). The main block is shuffled with a seeded generator: pass `?seed=<integer>` to reproduce an order, otherwise a random seed is drawn; the seed is saved in the downloaded JSON. Annotations are validated on load against the [annotation contract](ANNOTATIONS.md), and the task stops with a message naming the broken rule. Targets whose first onset is earlier than `minOnset` or whose visibility covers more than `maxVisibleShare` of the clip are skipped, generic labels are skipped, and each reviewed physical identity (`stableId`) yields one present trial.

Download results at the end; nothing is sent or persisted automatically. JSON includes the shuffle seed, trial/annotation snapshot, practice flag, key video time and wall time, normalized click and frozen video time, media errors/timeouts, settings, and scores. Keep this file before closing the tab. Present correctness requires a key during visibility and a click within a visible box plus tolerance. RT is key video time minus the first annotated visibility onset (ms); wall-clock RT is also retained. Media errors and timeouts are marked unscorable, distinct from absent answers. Loading/buffering has a separate playback deadline of clip duration + 30 s; ready=30 s, frozen click=60 s, post-playback absent response=60 s. A stalled load cannot hang the task indefinitely.

Open design choices/defaults (edit `defaults` in `core.mjs` or `settings` in the annotation file):

| Choice | Current default |
|---|---|
| Cue | Plain word label; no image cue. |
| Response | Space freezes, then one click; absent button after playback. |
| Spatial tolerance | 0.025 of each picture dimension beyond the box. No temporal grace. |
| Absent share | 0.25 of generated trials; demo inputs override to 0.5 so absent trials appear in tiny sets. Rounded count = present × share / (1 − share), so small sets can differ. Practice trials are taken from this set, not added to it. |
| Generic labels | object, food piece, person, container; configurable replacement list. |
| Identity merge | Only explicit reviewed `stableId`s join objects across cuts; objects without one stay separate targets. `cli.mjs suggest` proposes joins (same label, mutual unique best box IoU >= 0.25) for a person to review. |
| Early onset (`minOnset`) | 0.5 s. Targets first visible earlier are skipped, so a press at clip start cannot score as a detection. |
| Near-continuous visibility (`maxVisibleShare`) | 0.9 of the clip. Catches always-on objects whose masks drop out for a few frames. |
| Clip repetition | Every trial for a clip replays the same clip, so later trials of a clip may partly measure memory. Not yet controlled; options include one target per clip per participant or counterbalancing across participants. |

No segmentation/caption models, recruitment, consent flow, deployment, or data collection backend are included.

```sh
node --test visual_search_prototype/core.test.mjs
node visual_search_prototype/cli.mjs trials visual_search_prototype/demo.json
node visual_search_prototype/cli.mjs suggest /path/to/annotations.json
node visual_search_prototype/cli.mjs score /path/to/visual-search-results.json
```

`trials` validates the annotations and emits merged targets and absent trials; an optional third JSON file overrides settings. `suggest` prints proposed `stableId` joins for unreviewed objects; nothing is applied until a person copies accepted joins into the annotation file. `score` recomputes scores from downloaded raw responses without playing media. Tests cover stable-ID merging, join suggestions, annotation validation, exclusion rules, absent labels, practice hold-out and seeded order, visibility timing, tolerance, misses, and false alarms on synthetic data.
