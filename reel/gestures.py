"""How each gesture looks on the video. Pure functions: every frame of a gesture as HTML, drawn
into a sprite sheet by render.Renderer.gesture and played over the recording by compose.

- tap:    the dot pops in under the finger and one ring grows out and fades.
- double: the dot bounces twice and two rings come out 0.15 s apart.
- long:   the dot sinks and a ring fills around it, clockwise, while the finger holds; one ring
          comes out on release.
- swipe:  the dot travels from the start to the end of the gesture with a fading trail.

The dot is white and translucent with a thin dark edge, so it reads on any screen; the rings carry
the brand's accent, or white where the screen under the finger is too close to the accent.
"""
import math

TAP_HOLD = 0.2
DOUBLE_GAP = 0.15
LONG_HOLD = 1.0
DOT_POP = 0.1
DOT_FADE = 0.2
RING_LIFE = 0.45
RING_GROW = 2.3
TRAIL = 0.22  # seconds of path the trail covers behind the dot
COLUMNS = 8
# Seconds of screen kept before each gesture, even if nothing moves: what's about to be touched.
BEFORE = 0.8

# Below this contrast with the background, rings turn white (WCAG contrast ratio).
MIN_RING_CONTRAST = 1.9


def _ease_out(k):
    return 1 - (1 - k) ** 3


def _ease_in_out(k):
    return 4 * k ** 3 if k < 0.5 else 1 - (-2 * k + 2) ** 3 / 2


def _clamp(k):
    return min(max(k, 0.0), 1.0)


def duration(gesture, move=0.0):
    if gesture == "long":
        return LONG_HOLD + RING_LIFE + 0.05
    if gesture == "double":
        return DOUBLE_GAP + TAP_HOLD + max(DOT_FADE, RING_LIFE) + 0.05
    if gesture == "swipe":
        return DOT_POP + move + TRAIL + DOT_FADE
    return TAP_HOLD + max(DOT_FADE, RING_LIFE) + 0.05


def _dot_scale_tap(t, presses):
    """Pops in, then dips a little on each press."""
    scale = 0.5 + 0.5 * _ease_out(_clamp(t / DOT_POP))
    for start in presses:
        k = (t - start) / 0.12
        if 0 <= k <= 1:
            scale *= 1 - 0.16 * math.sin(math.pi * k)
    return scale


def tap_frame(t, gesture):
    """(dot scale, dot opacity, [(ring scale, ring opacity)], fill 0..1 or None) at t seconds."""
    rings, fill = [], None
    if gesture == "long":
        hold = LONG_HOLD
        scale = 0.5 + 0.5 * _ease_out(_clamp(t / DOT_POP))
        scale *= 1 - 0.14 * _ease_out(_clamp((t - DOT_POP) / 0.15))  # sinks while held
        if t > hold:
            scale = 0.86 + 0.14 * _ease_out(_clamp((t - hold) / 0.12))  # released
        fill = _clamp((t - DOT_POP) / (hold - DOT_POP)) if t <= hold + 0.08 else None
        ring_starts = [hold]
    elif gesture == "double":
        hold = DOUBLE_GAP + TAP_HOLD
        scale = _dot_scale_tap(t, [0.02, DOUBLE_GAP + 0.02])
        ring_starts = [0.02, DOUBLE_GAP + 0.02]
    else:
        hold = TAP_HOLD
        scale = _dot_scale_tap(t, [0.02])
        ring_starts = [0.02]
    opacity = 1 - _clamp((t - hold) / DOT_FADE)
    for start in ring_starts:
        k = (t - start) / RING_LIFE
        if 0 <= k <= 1:
            rings.append((1 + (RING_GROW - 1) * _ease_out(k), 0.9 * (1 - k)))
    return scale, opacity, rings, fill


def swipe_frame(t, move):
    """(progress 0..1 of the dot along the path, dot opacity, trail tail progress) at t seconds."""
    k = _clamp((t - DOT_POP) / move) if move > 0 else 1.0
    head = _ease_in_out(k)
    tail_t = t - DOT_POP - TRAIL
    tail = _ease_in_out(_clamp(tail_t / move)) if move > 0 else 1.0
    end = DOT_POP + move
    opacity = min(_clamp(t / DOT_POP), 1 - _clamp((t - end - TRAIL * 0.5) / DOT_FADE))
    return head, opacity, tail


def contrast(rgb_a, rgb_b):
    def luminance(rgb):
        channels = []
        for c in rgb:
            c = c / 255
            channels.append(c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4)
        r, g, b = channels
        return 0.2126 * r + 0.7152 * g + 0.0722 * b
    la, lb = sorted((luminance(rgb_a), luminance(rgb_b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def hex_rgb(color):
    color = color.lstrip("#")
    if len(color) == 3:
        color = "".join(c * 2 for c in color)
    return tuple(int(color[i:i + 2], 16) for i in (0, 2, 4))


def ring_color(accent, background_rgb):
    """The accent, or white where the screen around the finger is too close to it and white
    stands out more."""
    if background_rgb is None:
        return accent
    with_accent = contrast(hex_rgb(accent), background_rgb)
    if with_accent >= MIN_RING_CONTRAST or contrast((255, 255, 255), background_rgb) <= with_accent:
        return accent
    return "#FFFFFF"


def _dot(d, x, y, scale, opacity):
    edge = max(1.5, d * 0.035)
    return (f"<div class=gdot style='left:{x:.1f}px;top:{y:.1f}px;width:{d}px;height:{d}px;border-width:{edge:.1f}px;"
            f"transform:translate(-50%,-50%) scale({scale:.3f});opacity:{opacity:.3f}'></div>")


def _ring(d, x, y, scale, opacity, color):
    width = max(3, d * 0.065)
    halo = "rgba(0,0,0,.28)" if color.upper() in ("#FFF", "#FFFFFF") else "rgba(255,255,255,.75)"
    return (f"<div class=gring style='left:{x:.1f}px;top:{y:.1f}px;width:{d}px;height:{d}px;border:{width:.1f}px solid {color};"
            f"box-shadow:0 0 0 2px {halo};transform:translate(-50%,-50%) scale({scale:.3f});opacity:{opacity:.3f}'></div>")


def _fill(d, x, y, k, color):
    size = d * 1.45
    r = size / 2 - 4
    length = 2 * math.pi * r
    halo = "rgba(0,0,0,.28)" if color.upper() in ("#FFF", "#FFFFFF") else "rgba(255,255,255,.85)"
    return (f"<svg class=gfill style='left:{x - size / 2:.1f}px;top:{y - size / 2:.1f}px' width={size:.0f} height={size:.0f}>"
            f"<circle cx={size / 2:.1f} cy={size / 2:.1f} r={r:.1f} fill=none stroke='{halo}' stroke-width={max(5, d * 0.1):.1f} />"
            f"<circle cx={size / 2:.1f} cy={size / 2:.1f} r={r:.1f} fill=none stroke='{color}' stroke-width={max(3.5, d * 0.065):.1f} "
            f"stroke-linecap=round stroke-dasharray='{length * k:.1f} {length:.1f}' "
            f"transform='rotate(-90 {size / 2:.1f} {size / 2:.1f})' /></svg>")


def tap_cell(d):
    """Size of a tap-like gesture's cell: room for the rings at their largest."""
    return int(d * RING_GROW) + 16


def tap_frames(gesture, d, fps, color):
    """The HTML of every frame of a tap, double tap or long press, centred in a square cell."""
    cell = tap_cell(d)
    c = cell / 2
    frames = []
    for n in range(int(round(duration(gesture) * fps))):
        scale, opacity, rings, fill = tap_frame(n / fps, gesture)
        parts = [_ring(d, c, c, s, o, color) for s, o in rings]
        if fill is not None and opacity > 0:
            parts.append(_fill(d, c, c, fill, color))
        if opacity > 0:
            parts.append(_dot(d, c, c, scale, opacity))
        frames.append("".join(parts))
    return cell, cell, frames


def swipe_frames(d, start, end, move, fps, color):
    """Frames of a swipe from start to end (pixels, relative to the cell's top left)."""
    margin = d
    x0, y0 = start
    x1, y1 = end
    left, top = min(x0, x1) - margin, min(y0, y1) - margin
    w, h = int(abs(x1 - x0) + 2 * margin), int(abs(y1 - y0) + 2 * margin)
    ax, ay, bx, by = x0 - left, y0 - top, x1 - left, y1 - top
    frames = []
    for n in range(int(round(duration("swipe", move) * fps))):
        head, opacity, tail = swipe_frame(n / fps, move)
        hx, hy = ax + (bx - ax) * head, ay + (by - ay) * head
        tx, ty = ax + (bx - ax) * tail, ay + (by - ay) * tail
        parts = []
        if opacity > 0 and (abs(hx - tx) + abs(hy - ty)) > 1:
            parts.append(
                f"<svg class=gtrail width={w} height={h}><defs><linearGradient id=g{n} gradientUnits=userSpaceOnUse "
                f"x1={tx:.1f} y1={ty:.1f} x2={hx:.1f} y2={hy:.1f}><stop offset=0 stop-color='{color}' stop-opacity=0 />"
                f"<stop offset=1 stop-color='{color}' stop-opacity={0.7 * opacity:.2f} /></linearGradient></defs>"
                f"<line x1={tx:.1f} y1={ty:.1f} x2={hx:.1f} y2={hy:.1f} stroke='url(#g{n})' stroke-width={d * 0.32:.1f} "
                f"stroke-linecap=round /></svg>")
        if opacity > 0:
            parts.append(_dot(d, hx, hy, 1.0, opacity))
        frames.append("".join(parts))
    return (left, top), w, h, frames


# Swipes Maestro gives as a direction, as a fraction of the screen (finger from, finger to).
DIRECTIONS = {
    "UP": ((0.5, 0.7), (0.5, 0.3)),
    "DOWN": ((0.5, 0.3), (0.5, 0.7)),
    "LEFT": ((0.8, 0.5), (0.2, 0.5)),
    "RIGHT": ((0.2, 0.5), (0.8, 0.5)),
}
