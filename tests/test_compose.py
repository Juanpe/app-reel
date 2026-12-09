"""End to end on synthetic recordings: needs ffmpeg 7+ and Chrome, skipped without them."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest

from reel import compose, config, render


def can_compose():
    return shutil.which("ffmpeg") and shutil.which("ffprobe") and render.chrome()


def fake_recording(folder, name, size, seconds, actions, label):
    """A test pattern that freezes between actions, like an app waiting for the next tap."""
    video = os.path.join(folder, name, "raw.mp4")
    os.makedirs(os.path.dirname(video))
    w, h = size
    # Moving for 1 s around each action, still otherwise.
    moving = "+".join(f"between(t,{a['start']:.2f},{a['start'] + 1:.2f})" for a in actions)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                    f"testsrc2=size={w}x{h}:rate=30:duration={seconds}", "-vf",
                    f"select='{moving}+eq(n,0)',setpts=N/30/TB,tpad=stop_mode=clone:stop_duration={seconds}",
                    "-t", str(seconds), "-pix_fmt", "yuv420p", video], check=True)
    with open(os.path.join(folder, name, "timeline.json"), "w") as f:
        json.dump({"platform": name, "label": label, "video": "raw.mp4", "actions": actions}, f)
    return os.path.join(folder, name, "timeline.json")


@unittest.skipUnless(can_compose(), "needs ffmpeg and Chrome")
class Compose(unittest.TestCase):
    def test_every_format_from_two_platforms(self):
        work = tempfile.mkdtemp()
        try:
            tap = lambda t, x, y: {"t": t, "x": x, "y": y}  # noqa: E731
            ios = fake_recording(work, "ios", (390, 844), 12, [
                {"start": 2.0, "end": 4.0, "kind": "tap", "long": True, "label": "a", "tap": tap(2.2, 200, 400)},
                {"start": 7.0, "end": 8.0, "kind": "tap", "long": False, "label": "b", "tap": tap(7.1, 100, 700)},
            ], "iPhone")
            android = fake_recording(work, "android", (360, 800), 10, [
                {"start": 1.0, "end": 2.0, "kind": "tap", "long": True, "label": "a", "tap": tap(1.1, 180, 400)},
                {"start": 4.0, "end": 5.0, "kind": "tap", "long": False, "label": "b"},
            ], "Android")
            settings = config.load(None)
            spec = {"title": "Una prueba", "steps": ["Uno", "Dos", "Tres"], "clips": [ios, android],
                    "kicker": "Nuevo", "outro": "Ya disponible"}
            out = os.path.join(work, "out")
            made = compose.compose(spec, settings, out)
            names = sorted(os.path.basename(p) for p in made)
            self.assertEqual(names, ["cover.png", "post.txt", "pr.gif", "pr.mp4", "social-1x1.mp4", "social-9x16.mp4"])
            w, h, duration = compose.probe(os.path.join(out, "pr.mp4"))
            self.assertEqual((w, h), (1920, 1080))
            # Intro + three steps (at least their minimum) + outro, minus the two fades.
            minimum = compose.INTRO + 2 * 1.8 + 2.6 + compose.OUTRO - 2 * compose.FADE
            self.assertGreaterEqual(duration, minimum - 0.2)
            self.assertEqual(compose.probe(os.path.join(out, "social-9x16.mp4"))[:2], (1080, 1920))
            with open(os.path.join(out, "post.txt"), encoding="utf-8") as f:
                self.assertIn("1. Uno", f.read())
        finally:
            shutil.rmtree(work)


if __name__ == "__main__":
    unittest.main()
