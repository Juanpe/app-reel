"""Timing rules, free of I/O so they can be tested: which parts of a recording to keep, where each
step starts once the waits are cut, and how long each step lasts so several platforms stay in step.

Times are seconds from the start of a recording unless a name says otherwise.
"""

# A pause shorter than this stays as it is.
MIN_FREEZE = 0.9
# What's left of a long pause: a moment after the screen settles and just before it changes.
FREEZE_HEAD = 0.35
FREEZE_TAIL = 0.15
# Context kept before the first action and after the last one.
LEAD_IN = 0.6
HOLD_OUT = 1.2
# A caption shows up this long before its action, so it's read while the action happens.
CAPTION_LEAD = 0.6
# Shortest time on screen for a step, and for the last one (the result).
MIN_STEP = 1.8
MIN_LAST_STEP = 2.6


def _subtract(intervals, holes):
    """intervals minus holes, both [(start, end)]."""
    result = list(intervals)
    for h0, h1 in holes:
        pieces = []
        for a, b in result:
            if h1 <= a or h0 >= b:
                pieces.append((a, b))
                continue
            if h0 > a:
                pieces.append((a, h0))
            if h1 < b:
                pieces.append((h1, b))
        result = pieces
    return result


def kept_segments(actions, freezes, duration, protect=()):
    """The intervals to keep: from just before the first action to a short hold after the last,
    with every long freeze shortened to its head and tail.

    actions: [(start, end)] in order; freezes: [(start, end)] where the image doesn't change;
    protect: [(start, end)] never cut, even frozen (a gesture's marker is drawn there).
    """
    if not actions:
        return [(0.0, duration)]
    first = max(0.0, actions[0][0] - LEAD_IN)
    last = min(duration, actions[-1][1] + HOLD_OUT)
    segments, t = [], first
    for a, b in sorted(_subtract(freezes, protect)):
        if b <= first or a >= last or b - a < MIN_FREEZE:
            continue
        a, b = max(a, first), min(b, last)
        if a + FREEZE_HEAD > t:
            segments.append((t, a + FREEZE_HEAD))
        t = max(t, b - FREEZE_TAIL)
    if last > t:
        segments.append((t, last))
    return [(a, b) for a, b in segments if b - a > 0.05]


def map_time(segments, t):
    """Where time t of the recording falls in the cut clip (a cut-out time maps to the next kept frame)."""
    out = 0.0
    for a, b in segments:
        if t >= b:
            out += b - a
        elif t > a:
            return out + t - a
        else:
            return out
    return out


def step_starts(moments, n_steps, cut_duration):
    """When each of n_steps captions starts in the cut clip.

    moments: the cut-clip time of each action (the tap when known). Caption k goes with action k;
    captions beyond the actions share what's left after the last one (the result).
    """
    starts = [max(0.0, m - CAPTION_LEAD) for m in moments[:n_steps]]
    if not starts:
        starts = [0.0]
    starts[0] = 0.0
    extra = n_steps - len(starts)
    if extra > 0:
        after = (moments[-1] + 0.4) if moments else 0.0
        span = max(cut_duration - after, 0.0)
        for i in range(extra):
            starts.append(min(cut_duration, after + span * i / extra))
    # Never go backwards (two actions close together).
    for i in range(1, len(starts)):
        starts[i] = max(starts[i], starts[i - 1])
    return starts


def sync_plan(clip_starts, clip_durations):
    """How long each step lasts in the final video, the same for every clip.

    clip_starts: per clip, the step starts (same number of steps); clip_durations: per clip.
    Returns (targets, pads): targets[i] is step i's length; pads[k][i] is how long clip k holds its
    last frame of step i to reach it.
    """
    n = len(clip_starts[0])
    bounds = [list(s) + [d] for s, d in zip(clip_starts, clip_durations)]
    targets = []
    for i in range(n):
        longest = max(b[i + 1] - b[i] for b in bounds)
        targets.append(max(longest, MIN_LAST_STEP if i == n - 1 else MIN_STEP))
    pads = [[targets[i] - (b[i + 1] - b[i]) for i in range(n)] for b in bounds]
    return targets, pads


def synced_time(clip_bounds, pads, t):
    """Where time t of a cut clip lands once its steps are padded (taps keep their place in the step)."""
    out = 0.0
    for i in range(len(pads)):
        a, b = clip_bounds[i], clip_bounds[i + 1]
        if t < b or i == len(pads) - 1:
            return out + max(0.0, t - a)
        out += (b - a) + pads[i]
    return out
