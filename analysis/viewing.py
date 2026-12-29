"""How each clip was watched, as both experiments record it since 2026-12-28.

Descriptive only: it never decides which answers count. Exports saved before the
experiments recorded it lack these fields; they read as unknown, never as an
uninterrupted viewing.
"""
from .loader import INTERRUPTIONS

COLUMNS = ('hidden_ms', 'hidden_count', 'hidden_clip_seconds', 'window_unfocused', 'playback_rates',
           'playback_rate_changed', 'retry_count', 'earlier_errors', 'interruptions',
           'window_width_at_start', 'window_height_at_start', 'smallest_window_width', 'smallest_window_height',
           'pixel_ratio_at_start', 'pixel_ratio_changed')
SOUND_COLUMNS = ('muted_at_start', 'volume_at_start', 'sound_changed')


def uninterrupted(rows):
    """The included answers without those known to come from an interrupted viewing."""
    return [r for r in rows if r['included'] and not r['interruptions']]


def recorded(rows):
    return [r for r in rows if r['included'] and r['interruptions'] is not None]


def viewing_summary(rows):
    """Report sentences about the included answers' viewings."""
    included, known = [r for r in rows if r['included']], recorded(rows)
    if not known:
        return ['No included answer records how its clip was watched (the export is older than that record), '
                'so interruptions are unknown and no comparison is made.']
    counts = ', '.join(f'{label} {sum(name in r["interruptions"] for r in known)}' for name, label in INTERRUPTIONS)
    lines = [f'{sum(bool(r["interruptions"]) for r in known)} of {len(known)} included answers with a viewing record '
             f'followed an interrupted viewing ({counts}; one viewing can count under several).'
             + (f' {len(included) - len(known)} included answers have no viewing record and stay in the comparison.'
                if len(known) < len(included) else ''),
             f'The browser window lacked focus at some point in {sum(r["window_unfocused"] is True for r in known)} '
             'viewings; that alone is not counted as an interruption.']
    sized = [r for r in known if r['window_width_at_start'] is not None]
    if sized:
        smaller = sum(r['smallest_window_width'] < r['window_width_at_start']
                      or r['smallest_window_height'] < r['window_height_at_start'] for r in sized)
        lines.append(f'The browser window was smaller than at the start of the clip in {smaller} of {len(sized)} viewings, '
                     f'and the display scale (zoom) changed in {sum(r["pixel_ratio_changed"] is True for r in sized)}, before the answer '
                     'was complete. Part of the picture or the buttons may then have been off the screen. Neither is counted '
                     'as an interruption.')
    if 'muted_at_start' in known[0]:
        lines.append(f'The player was muted or at zero volume at the start of '
                     f'{sum(r["muted_at_start"] is True or r["volume_at_start"] == 0 for r in known)} viewings, and its '
                     f'sound setting changed during {sum(r["sound_changed"] is True for r in known)}. Neither is counted as '
                     'an interruption, and neither shows whether the sound was heard.')
    return lines
