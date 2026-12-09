"""Web recordings with Playwright, installed once into reel's cache. It drives the Google Chrome
already installed (reel needs it for the titles), so no browser download is needed; without
Chrome it installs Playwright's Chromium."""
import json
import os
import shutil
import subprocess

from . import ReelError, log, render

PLAYWRIGHT = "1.49.1"


def cache_dir():
    base = os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache")
    return os.path.join(base, "reel", f"playwright-{PLAYWRIGHT}")


def ensure_playwright():
    if not shutil.which("node") or not shutil.which("npm"):
        raise ReelError("Web recordings need Node.js (node and npm on the PATH).")
    target = cache_dir()
    if not os.path.isdir(os.path.join(target, "node_modules", "playwright")):
        log(f"Installing Playwright {PLAYWRIGHT} into {target}")
        os.makedirs(target, exist_ok=True)
        with open(os.path.join(target, "package.json"), "w") as f:
            json.dump({"name": "reel-playwright", "private": True}, f)
        subprocess.run(["npm", "install", "--silent", "--prefix", target, f"playwright@{PLAYWRIGHT}"], check=True)
    return target


def browser_channel(playwright_dir):
    if render.chrome() and os.path.exists("/Applications/Google Chrome.app"):
        return "chrome"
    subprocess.run([os.path.join(playwright_dir, "node_modules", ".bin", "playwright"), "install", "chromium"],
                   check=True)
    return None


def frames_to_video(frames, end_ms, out):
    """Chrome sends a frame only when the page changes; each one lasts until the next."""
    listing = out + ".txt"
    with open(listing, "w") as f:
        for i, frame in enumerate(frames):
            following = frames[i + 1]["t_ms"] if i + 1 < len(frames) else end_ms
            f.write(f"file '{frame['file']}'\nduration {max(following - frame['t_ms'], 1) / 1000:.3f}\n")
        f.write(f"file '{frames[-1]['file']}'\n")
    proc = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", listing,
                           "-vf", "fps=30,scale=trunc(iw/2)*2:trunc(ih/2)*2", "-c:v", "libx264", "-crf", "16",
                           "-pix_fmt", "yuv420p", out], capture_output=True, text=True)
    os.remove(listing)
    if proc.returncode != 0:
        raise ReelError(f"ffmpeg couldn't join the web frames:\n{proc.stderr.strip()[-800:]}")
    return out


def record(demo, out_dir, setup=None, url=None, viewport=(1280, 800), locale="es-ES", env=None):
    """Runs the demo script; returns (video path, start_ms, actions, pixels per CSS pixel)."""
    playwright_dir = ensure_playwright()
    runner = os.path.join(os.path.dirname(__file__), "web_runner.cjs")
    config = {"playwrightDir": playwright_dir, "channel": browser_channel(playwright_dir), "outDir": out_dir, "setup": setup and os.path.abspath(setup),
              "demo": os.path.abspath(demo), "url": url, "locale": locale,
              "viewport": {"width": viewport[0], "height": viewport[1]}}
    environment = dict(os.environ, REEL_WEB=json.dumps(config), **(env or {}))
    proc = subprocess.run(["node", runner], capture_output=True, text=True, env=environment)
    if proc.returncode != 0:
        raise ReelError(f"The web demo failed:\n{proc.stderr.strip()[-1500:]}")
    result = json.loads(proc.stdout.strip().splitlines()[-1])
    video = frames_to_video(result["frames"], result["end_ms"], os.path.join(out_dir, "raw.mp4"))
    shutil.rmtree(os.path.join(out_dir, "frames"), ignore_errors=True)
    width = int(subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width",
                                "-of", "csv=p=0", video], capture_output=True, text=True).stdout.strip() or viewport[0])
    return video, result["start_ms"], result["actions"], width / viewport[0]
