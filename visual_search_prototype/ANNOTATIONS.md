# Annotation input (version 1)

One JSON file contains `version: 1`, optional `settings`, and a `clips` array. See [demo.json](demo.json) for a complete small input. Each clip has:

| Field | Meaning |
|---|---|
| `id`, `media`, `duration` | Unique clip ID, video URL relative to the annotation JSON (or absolute URL), length in seconds. |
| `approximate`, `provenance` | Whether hand-derived/approximate; source, method and limitations. |
| `absentLabels` | Human-checked plausible words for objects absent from the **whole** clip. The generator excludes labels in any annotation, but cannot detect unannotated objects. |
| `segments` | Ordered shots/cuts: `id`, `start`, `end`, `objects`. Times throughout are absolute clip seconds, **not** segment-local. |

Each segment-local object contains `id` (tracker ID), `label` (cue-ready name), optional `stableId` (reviewed physical identity shared across shots), `visibility: [[start,end], ...]`, and `regions: [{start,end,box:[x,y,width,height]}, ...]`. All intervals are half-open `[start,end)`. Coordinates are normalized to the actual video picture, origin top left, each value in `[0,1]`, with `x+width<=1`, `y+height<=1`. Regions must cover all visible times; every box must have positive size. Segments must cover the clip without overlap. Track IDs must be unique within their segment; stable IDs must identify at most one object per segment and use a consistent label. A missing region makes a click incorrect, never automatically correct.

GroundingDINO detections map from pixel `xyxy` to normalized `xywh`; use the prompt/category as `label`. SAM2.1 track IDs become `id`. For each frame with a nonempty mask, emit its tight bounding box for `[frame_time,next_frame_time)` (last end is clip duration). Union these frame intervals for visibility. Coalesce consecutive equal boxes if desired. No interpolation is performed: a coarse interval asserts the same box for its full duration. SAM polygons or RLE may be retained as additional metadata, but this prototype scores **boxes only**, not mask pixels. Retain the full mask externally for later scoring.

Clip IDs must be unique in the file and segment IDs unique within a clip. The task and `cli.mjs trials` validate these rules when annotations load and stop with a message naming the clip, segment, object and broken rule (for example, segment-local times show up as intervals outside their segment).

At run time `mergeObjects` joins objects across cuts **only** on an explicit, reviewed `stableId`; it preserves source IDs and unions visibility. Objects without a `stableId` stay separate targets, even with the same label in the same place. To help reviewers, `node cli.mjs suggest annotations.json` runs an offline spatial matcher: it normalizes labels (trim/lowercase), compares the last box of an earlier track to the first box in the next segment, and proposes a same-label join with IoU >= 0.25 (`minIoU` in the options file) only when each side is the other's unique best match. Ties are not proposed. This is a suggestion, **not re-identification**: camera cuts, moving objects, or multiple bowls need a person to accept or reject each proposal and write accepted joins into the file as `stableId`s. Distinct same-label objects remain distinct targets, although their word cues may be ambiguous; curate labels or exclude that label for a study.

All annotation fields may be retained in the source JSON. Downloaded results snapshot each merged target's visibility, boxes, source identities, trial settings and annotation version. Keep original annotation files with study records; this prototype does not fetch remote model outputs or run segmentation.
