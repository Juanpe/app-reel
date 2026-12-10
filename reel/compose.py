"""From raw recordings (one timeline.json per platform) to the finished videos.

1. Cut the waits from each recording (freezedetect + the actions' times).
2. Line the platforms up step by step, holding the last frame of the faster one.
3. Lay them out for each format, with the frame, the captions, a circle on every tap, and the
   intro and outro cards.
"""
import json
import os
import re
import shutil
import subprocess
import tempfile

from . import ReelError, gestures, log, timeline
from .render import Renderer, esc

FPS = 30
INTRO = 2.2
OUTRO = 2.0
FADE = 0.4
GITHUB_FREE_LIMIT = 10 * 1024 * 1024


def ffmpeg(*args):
    proc = subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *args], capture_output=True, text=True)
    if proc.returncode != 0:
        raise ReelError(f"ffmpeg failed:\n{proc.stderr.strip()[-1200:]}")
    return proc


def probe(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                          "stream=width,height:format=duration", "-of", "json", path],
                         capture_output=True, text=True, check=True).stdout
    data = json.loads(out)
    stream = data["streams"][0]
    return int(stream["width"]), int(stream["height"]), float(data["format"]["duration"])


def freezes(video, until):
    err = subprocess.run(["ffmpeg", "-hide_banner", "-t", f"{until:.3f}", "-i", video, "-vf",
                          "scale=270:-2,freezedetect=n=0.002:d=0.5", "-an", "-f", "null", "-"],
                         capture_output=True, text=True).stderr
    starts = [float(x) for x in re.findall(r"freeze_start: ([\d.]+)", err)]
    ends = [float(x) for x in re.findall(r"freeze_end: ([\d.]+)", err)]
    ends += [until] * (len(starts) - len(ends))
    return list(zip(starts, ends))


def encode(out, crf="16", preset="fast"):
    return ["-c:v", "libx264", "-crf", crf, "-preset", preset, "-pix_fmt", "yuv420p", "-r", str(FPS), out]


class Clip:
    """One platform's recording, cut and timed."""

    def __init__(self, path):
        with open(path) as f:
            data = json.load(f)
        root = os.path.dirname(os.path.abspath(path))
        self.label = data.get("label") or data.get("platform", "")
        self.video = os.path.join(root, data["video"])
        self.width, self.height, self.duration = probe(self.video)
        self.actions = data["actions"]
        if not self.actions:
            raise ReelError(f"{path} has no actions: nothing to show.")
        self.segments = []
        self.cut_path = None
        self.cut_duration = 0.0
        self.starts = []
        self.marks = []  # gestures to draw: {t, gesture, x, y} or {t, gesture: swipe, path, move}

    def cut(self, n_steps, work, index):
        spans = [(a["start"], a["end"]) for a in self.actions]
        until = min(self.duration, spans[-1][1] + timeline.HOLD_OUT)
        self.segments = timeline.kept_segments(spans, freezes(self.video, until), self.duration, self.protected())
        self.cut_duration = sum(b - a for a, b in self.segments)
        moments = []
        for action in self.actions:
            tap = action.get("tap")
            t = timeline.map_time(self.segments, tap["t"] if tap else action["start"])
            moments.append(t)
            gesture = action.get("gesture") or ("long" if action.get("long") else "tap" if tap else None)
            if tap and gesture in ("tap", "double", "long"):
                self.marks.append({"t": t, "gesture": gesture, "x": tap["x"], "y": tap["y"]})
            elif gesture == "swipe" and action.get("path"):
                path = action["path"]
                points = ([[x * self.width, y * self.height] for x, y in path["rel"]] if "rel" in path else path["px"])
                self.marks.append({"t": t, "gesture": "swipe", "path": points, "move": action.get("move", 0.4)})
        self.starts = timeline.step_starts(moments, n_steps, self.cut_duration)
        # The simulator records a frame only when the screen changes: at a constant frame rate first,
        # so trim keeps the still screen at the start of each segment instead of dropping it (which
        # would make the cut shorter than map_time says and the gestures late).
        n = len(self.segments)
        split = f"[0:v]fps={FPS},split={n}" + "".join(f"[r{i}]" for i in range(n)) + ";"
        parts = "".join(f"[r{i}]trim={a:.3f}:{b:.3f},setpts=PTS-STARTPTS[s{i}];" for i, (a, b) in enumerate(self.segments))
        chain = "".join(f"[s{i}]" for i in range(n))
        self.cut_path = os.path.join(work, f"cut{index}.mp4")
        ffmpeg("-i", self.video, "-filter_complex",
               f"{split}{parts}{chain}concat=n={n}:v=1:a=0[v]", "-map", "[v]", *encode(self.cut_path))

    def protected(self):
        """Where a gesture's marker plays, and the moment before it (what's about to be touched):
        kept even when the screen doesn't change."""
        spans = []
        for action in self.actions:
            gesture = action.get("gesture") or ("long" if action.get("long") else "tap" if action.get("tap") else None)
            if gesture:
                t = action["tap"]["t"] if action.get("tap") else action["start"]
                spans.append((t - gestures.BEFORE, t + gestures.duration(gesture, action.get("move", 0.4))))
        return spans

    def sync(self, pads, work, index):
        """Holds the last frame of each step as long as pads says; taps move with their step."""
        bounds = list(self.starts) + [self.cut_duration]
        n = len(pads)
        parts = "".join(
            f"[0:v]trim={bounds[i]:.3f}:{bounds[i + 1]:.3f},setpts=PTS-STARTPTS,"
            f"tpad=stop_mode=clone:stop_duration={pads[i]:.3f}[s{i}];" for i in range(n))
        chain = "".join(f"[s{i}]" for i in range(n))
        out = os.path.join(work, f"sync{index}.mp4")
        ffmpeg("-i", self.cut_path, "-filter_complex", f"{parts}{chain}concat=n={n}:v=1:a=0[v]", "-map", "[v]", *encode(out))
        self.synced_path = out
        self.synced_marks = []
        for mark in self.marks:
            t = timeline.synced_time(bounds, pads, mark["t"])
            x, y = (mark["x"], mark["y"]) if "x" in mark else mark["path"][0]
            self.synced_marks.append(dict(mark, t=t, bg=sample_rgb(out, max(0.0, t - 0.05), x, y, self.width, self.height)))

    @property
    def portrait(self):
        return self.height > self.width


# ------------------------------------------------------------------ layouts

def fit(clips, area, gap, label_space):
    """Boxes for clips side by side, as large as the area allows, centred in it."""
    x0, y0, w0, h0 = area
    h = h0 - label_space
    widths = [h * c.width / c.height for c in clips]
    total = sum(widths) + gap * (len(clips) - 1)
    if total > w0:
        k = w0 / total
        h, widths = h * k, [w * k for w in widths]
        total = w0
    x = x0 + (w0 - total) / 2
    y = y0 + (h0 - label_space - h) / 2
    boxes = []
    for w in widths:
        boxes.append((round(x / 2) * 2, round(y / 2) * 2, round(w / 2) * 2, round(h / 2) * 2))
        x += w + gap
    return boxes


LAYOUTS = {
    # name: canvas size, the area for the recordings, whether captions are a step list or a pill
    "pr": {"size": (1920, 1080), "area": (880, 60, 930, 960), "gap": 70, "labels": True},
    "social-9x16": {"size": (1080, 1920), "area": (60, 360, 960, 1380), "gap": 40, "labels": False},
    "social-1x1": {"size": (1080, 1080), "area": (60, 250, 960, 690), "gap": 40, "labels": False},
}


def frame_markup(spec, layout_name, boxes, clips, step, brand):
    """Everything around the recordings: the canvas with a hole per recording, bezels, texts."""
    layout = LAYOUTS[layout_name]
    W, H = layout["size"]
    path = f"M0 0H{W}V{H}H0Z"
    parts = ""
    for (x, y, w, h), clip in zip(boxes, clips):
        r = int(w * 0.11) if clip.portrait else 14
        bezel = max(4, int(w * 0.028)) if clip.portrait else 3
        path += (f" M{x + r} {y}H{x + w - r}A{r} {r} 0 0 1 {x + w} {y + r}V{y + h - r}A{r} {r} 0 0 1 {x + w - r} {y + h}"
                 f"H{x + r}A{r} {r} 0 0 1 {x} {y + h - r}V{y + r}A{r} {r} 0 0 1 {x + r} {y}Z")
        parts += (f"<div style='position:absolute;left:{x}px;top:{y}px;width:{w}px;height:{h}px;border-radius:{r}px;"
                  f"box-shadow:0 0 0 {bezel}px {brand['ink']},0 30px 60px {int(w * 0.02)}px rgba(0,0,0,.14)'></div>")
        if layout["labels"] and len(clips) > 1:
            parts += f"<div class=label style='left:{x}px;top:{y + h + 30}px;width:{w}px'>{esc(clip.label)}</div>"
    svg = (f"<svg width={W} height={H} style='position:absolute;inset:0'>"
           f"<path fill='{brand['canvas']}' fill-rule='evenodd' d='{path}'/></svg>")
    steps = spec["steps"]
    logo = brand.get("logo")
    if layout_name == "pr":
        small = len(steps) > 5
        num, text, gap = (38, 26, 18) if small else (44, 32, 26)
        items = "".join(
            f"<li class='{'on' if i == step else ''}' style='margin-top:{gap}px'>"
            f"<span class=num style='width:{num}px;height:{num}px;font-size:{num // 2}px'>{i + 1}</span>"
            f"<span class=text style='font-size:{text}px'>{esc(s)}</span></li>" for i, s in enumerate(steps))
        text_block = (f"<div style='position:absolute;left:110px;top:{150 if not small else 110}px;width:{boxes[0][0] - 200}px'>"
                      + (f"<img class=logo src='file://{logo}' style='width:190px;margin-bottom:56px'>" if logo else "")
                      + (f"<div class=kicker style='font-size:20px'>{esc(spec['kicker'])}</div>" if spec.get("kicker") else "")
                      + f"<h1 style='font-size:54px;margin-top:20px'>{esc(spec['title'])}</h1>"
                      f"<ol class=steps style='margin-top:{40 if not small else 24}px'>{items}</ol></div>")
    else:
        square = layout_name == "social-1x1"
        kicker = (f"<div class=kicker style='font-size:{24 if square else 30}px'>{esc(spec['kicker'])}</div>"
                  if spec.get("kicker") else "")
        text_block = (f"<div style='position:absolute;left:0;right:0;top:{40 if square else 70}px;text-align:center'>{kicker}"
                      f"<h1 style='font-size:{42 if square else 58}px;margin:{14 if square else 22}px auto 0;"
                      f"max-width:{960}px'>{esc(spec['title'])}</h1></div>")
        if step is not None:
            size = 30 if square else 40
            text_block += (f"<div style='position:absolute;left:0;right:0;bottom:{30 if square else 70}px;display:flex;"
                           f"justify-content:center'><div class=caption style='font-size:{size}px;border-radius:{size * .7}px;"
                           f"padding:{size * .55}px {size * .85}px;max-width:960px'>"
                           f"<span class=num style='width:{size * 1.3}px;height:{size * 1.3}px;font-size:{size * .7}px'>"
                           f"{step + 1}</span>{esc(steps[step])}</div></div>")
    return svg + parts + text_block


def sample_rgb(video, t, x, y, width, height):
    """The average colour of the screen around (x, y) at t, over about the ring's area (small text
    under the finger would otherwise turn white into grey), or None if ffmpeg can't tell."""
    size = max(24, min(int(width * 0.12), width, height))
    left = int(min(max(x - size / 2, 0), width - size))
    top = int(min(max(y - size / 2, 0), height - size))
    proc = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t:.3f}", "-i", video, "-frames:v", "1",
                           "-vf", f"crop={size}:{size}:{left}:{top},scale=1:1:flags=area", "-f", "rawvideo",
                           "-pix_fmt", "rgb24", "-"], capture_output=True)
    return tuple(proc.stdout[:3]) if proc.returncode == 0 and len(proc.stdout) >= 3 else None


def place_gestures(renderer, clips, boxes, d, accent, layout_name):
    """Sprites to draw and where: ([(path, w, h, count)], [(sprite index, x, y, t)])."""
    sprites, overlays, cache = [], [], {}
    for c, (clip, (bx, by, bw, bh)) in enumerate(zip(clips, boxes)):
        sx, sy = bw / clip.width, bh / clip.height
        for m, mark in enumerate(clip.synced_marks):
            color = gestures.ring_color(accent, mark.get("bg"))
            if mark["gesture"] == "swipe":
                (x0, y0), (x1, y1) = mark["path"]
                (left, top), w, h, frames = gestures.swipe_frames(
                    d, (bx + x0 * sx, by + y0 * sy), (bx + x1 * sx, by + y1 * sy), mark["move"], FPS, color)
                sprites.append(renderer.sprite(frames, w, h, f"{layout_name}-swipe-{c}-{m}"))
                overlays.append((len(sprites) - 1, left, top, mark["t"]))
                continue
            key = (mark["gesture"], color)
            if key not in cache:
                w, h, frames = gestures.tap_frames(mark["gesture"], d, FPS, color)
                sprites.append(renderer.sprite(frames, w, h, f"{layout_name}-{mark['gesture']}-{color.strip('#')}"))
                cache[key] = len(sprites) - 1
            cell = gestures.tap_cell(d)
            overlays.append((cache[key], bx + mark["x"] * sx - cell / 2, by + mark["y"] * sy - cell / 2, mark["t"]))
    return sprites, overlays

def compose_format(spec, layout_name, clips, step_starts, total, renderer, out, work):
    brand = renderer.brand
    layout = LAYOUTS[layout_name]
    W, H = layout["size"]
    boxes = fit(clips, layout["area"], layout["gap"], 60 if layout["labels"] and len(clips) > 1 else 0)
    frames = [renderer.png(frame_markup(spec, layout_name, boxes, clips, i, brand), W, H, f"{layout_name}-step{i}")
              for i in range(len(spec["steps"]))]
    intro = renderer.card("intro", spec.get("kicker"), spec["title"], W, H)
    outro = renderer.card("outro", None, spec["outro"], W, H)
    touch_d = max(40, int(min(b[2] for b in boxes) * 0.13))
    sprites, overlays = place_gestures(renderer, clips, boxes, touch_d, brand["accent"], layout_name)

    inputs, graph = [], []
    for clip in clips:
        inputs += ["-i", clip.synced_path]
    for f in frames:
        inputs += ["-loop", "1", "-t", f"{total:.3f}", "-i", f]
    inputs += ["-loop", "1", "-t", f"{INTRO:.2f}", "-i", intro, "-loop", "1", "-t", f"{OUTRO:.2f}", "-i", outro]
    for path, _, _, count in sprites:
        inputs += ["-loop", "1", "-framerate", str(FPS), "-t", f"{count / FPS:.3f}", "-i", path]
    n, nf = len(clips), len(frames)
    i_intro, i_outro = n + nf, n + nf + 1
    graph.append(f"color=c={brand['canvas']}:s={W}x{H}:r={FPS}:d={total:.3f}[bg0]")
    for i, (x, y, w, h) in enumerate(boxes):
        graph.append(f"[{i}:v]scale={w}:{h}:flags=lanczos,setsar=1[p{i}]")
        graph.append(f"[bg{i}][p{i}]overlay={x}:{y}:shortest=1[bg{i + 1}]")
    last = f"bg{n}"
    marks = list(step_starts) + [total]
    for k in range(nf):
        graph.append(f"[{last}][{n + k}:v]overlay=0:0:enable='between(t,{marks[k]:.3f},{marks[k + 1] - 0.001:.3f})'[f{k}]")
        last = f"f{k}"
    # Each gesture plays its sprite once: the frames cropped one by one, shifted to its moment.
    columns = gestures.COLUMNS
    for k, (_, w, h, _) in enumerate(sprites):
        mine = [j for j, overlay in enumerate(overlays) if overlay[0] == k]
        graph.append(f"[{i_outro + 1 + k}:v]format=rgba,crop={w}:{h}:'mod(n,{columns})*{w}':'floor(n/{columns})*{h}',"
                     f"split={len(mine)}" + "".join(f"[t{j}]" for j in mine))
    for j, (_, px, py, t) in enumerate(overlays):
        graph.append(f"[t{j}]setpts=PTS-STARTPTS+{max(0, t - 0.05):.3f}/TB[s{j}]")
        graph.append(f"[{last}][s{j}]overlay={px:.0f}:{py:.0f}:eof_action=pass[k{j}]")
        last = f"k{j}"
    graph.append(f"[{last}]format=yuv420p,setsar=1[body]")
    graph.append(f"[{i_intro}:v]fps={FPS},format=yuv420p,setsar=1[intro]")
    graph.append(f"[{i_outro}:v]fps={FPS},format=yuv420p,setsar=1[outro]")
    graph.append(f"[intro][body]xfade=transition=fade:duration={FADE}:offset={INTRO - FADE:.3f}[a]")
    graph.append(f"[a][outro]xfade=transition=fade:duration={FADE}:offset={INTRO - FADE + total - FADE:.3f}[v]")
    script = os.path.join(work, f"{layout_name}.filter")
    with open(script, "w") as f:
        f.write(";\n".join(graph))
    # "-/filter_complex <file>" reads the graph from a file (ffmpeg 7 and later).
    ffmpeg(*inputs, "-/filter_complex", script, "-map", "[v]", "-c:v", "libx264", "-preset", "slow",
           "-crf", "22", "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-r", str(FPS), out)
    return out


def gif(video, out, width=800):
    ffmpeg("-i", video, "-vf", f"fps=12,scale={width}:-1:flags=lanczos,split[a][b];[a]palettegen=stats_mode=diff[p];"
           f"[b][p]paletteuse=dither=bayer:bayer_scale=4:diff_mode=rectangle", out)


def post_text(spec, config):
    lines = [spec["title"], ""] + [f"{i + 1}. {s}" for i, s in enumerate(spec["steps"])]
    footer = spec.get("post") or config["texts"].get("post_footer")
    if footer:
        lines += ["", footer]
    return "\n".join(lines) + "\n"


def compose(spec, config, out_dir, formats=None):
    formats = formats or config["formats"]
    os.makedirs(out_dir, exist_ok=True)
    work = tempfile.mkdtemp(prefix="reel-compose-")
    try:
        clips = [Clip(path) for path in spec["clips"]]
        n_steps = len(spec["steps"])
        for k, clip in enumerate(clips):
            clip.cut(n_steps, work, k)
            log(f"{clip.label}: {len(clip.actions)} actions, {clip.duration:.1f} s recorded, {clip.cut_duration:.1f} s kept")
        targets, pads = timeline.sync_plan([c.starts for c in clips], [c.cut_duration for c in clips])
        for k, clip in enumerate(clips):
            clip.sync(pads[k], work, k)
        starts, t = [], 0.0
        for d in targets:
            starts.append(t)
            t += d
        total = t
        renderer = Renderer(config, work)
        made = []
        social = [clips[min(config.get("social_clip", 0), len(clips) - 1)]]
        for name in ("pr", "social-9x16", "social-1x1"):
            if name in formats:
                made.append(compose_format(spec, name, clips if name == "pr" else social, starts, total, renderer,
                                           os.path.join(out_dir, f"{name}.mp4"), work))
        if "gif" in formats:
            source = os.path.join(out_dir, "pr.mp4") if "pr" in formats else made[0]
            made.append(os.path.join(out_dir, "pr.gif"))
            gif(source, made[-1])
        if "cover" in formats:
            source = os.path.join(out_dir, "social-9x16.mp4") if "social-9x16" in formats else made[0]
            made.append(os.path.join(out_dir, "cover.png"))
            at = INTRO - FADE + starts[-1] + min(targets[-1] * 0.6, 1.5)
            ffmpeg("-ss", f"{at:.2f}", "-i", source, "-frames:v", "1", made[-1])
        if "post" in formats:
            made.append(os.path.join(out_dir, "post.txt"))
            with open(made[-1], "w") as f:
                f.write(post_text(spec, config))
        for path in made:
            if path.endswith(".mp4") and os.path.getsize(path) > GITHUB_FREE_LIMIT:
                log(f"{os.path.basename(path)} is over 10 MB: GitHub's limit for videos on Free plans.")
        return made
    finally:
        if os.environ.get("REEL_KEEP_WORK"):
            log(f"work files kept in {work}")
        else:
            shutil.rmtree(work, ignore_errors=True)
