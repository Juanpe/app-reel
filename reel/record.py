"""Records one platform: prepares the app off camera, then records only the demo, and writes the
recording with its timeline (when each action happened and where each tap landed).

timeline.json:
  {"platform", "label", "video": "raw.mp4", "actions": [{"start", "end", "kind", "long", "label",
   "tap": {"t", "x", "y"}}]}   times in seconds from the recording's first frame, taps in its pixels.
"""
import json
import os
import shutil

from . import ReelError, devices, log, maestro, web

LABELS = {"ios": "iPhone", "android": "Android", "web": "Web"}


def _relative(found_actions, start_ms, scale):
    result = []
    for action in found_actions:
        item = {"start": (action["start_ms"] - start_ms) / 1000, "end": (action["end_ms"] - start_ms) / 1000,
                "kind": action["kind"], "long": action.get("long", False), "label": action.get("label", "")}
        if action.get("gesture"):
            item["gesture"] = action["gesture"]
        if action.get("path"):
            # A path in Maestro's units becomes pixels; a fraction of the screen stays one.
            (x0, y0), (x1, y1) = action["path"]
            if action.get("path_units") == "abs":
                item["path"] = {"px": [[x0 * scale, y0 * scale], [x1 * scale, y1 * scale]]}
            else:
                item["path"] = {"rel": [[x0, y0], [x1, y1]]}
            item["move"] = action.get("move", 0.4)
        tap = action.get("tap")
        if tap:
            item["tap"] = {"t": (tap["t_ms"] - start_ms) / 1000, "x": tap["x"] * scale, "y": tap["y"] * scale}
        result.append(item)
    return [a for a in result if a["end"] > 0]


def _write(out_dir, platform, label, video_name, actions):
    data = {"platform": platform, "label": label or LABELS[platform], "video": video_name, "actions": actions}
    path = os.path.join(out_dir, "timeline.json")
    with open(path, "w") as f:
        json.dump(data, f, indent=1, ensure_ascii=False)
    return path


def prepare(platform, config, app=None, app_id=None, fresh=True):
    """reel's device for the platform, booted and in the video's language, with the app installed.
    Returns (device, the id Maestro's --device takes, pixels per Maestro unit by default)."""
    if not shutil.which("maestro"):
        raise ReelError("maestro isn't on the PATH (https://maestro.dev, or pin it with mise).")
    if app and not app_id:
        raise ReelError("--app-id is needed with --app (the bundle id or package name).")
    language, region = config["language"], config["region"]
    if platform == "ios":
        device = devices.IOSSimulator.ensure(config["devices"]["ios"], language=language, region=region)
        if app:
            device.install(app, app_id, fresh=fresh)
        return device, device.udid, 3.0
    if platform == "android":
        device = devices.AndroidEmulator.ensure(config["devices"]["android_avd"], config["devices"]["android_device"],
                                                language=language, region=region)
        if app:
            device.install(app, app_id, language=language, region=region, fresh=fresh)
        return device, device.serial, 1.0
    raise ReelError(f"Unknown platform {platform}")


def record(platform, demo, out_dir, config, app=None, app_id=None, setup=None, label=None, fresh=True,
           url=None, verbose=False):
    out_dir = os.path.abspath(out_dir)
    os.makedirs(out_dir, exist_ok=True)
    language, region = config["language"], config["region"]
    raw = os.path.join(out_dir, "raw.mp4")
    if platform == "web":
        _, start_ms, found, scale = web.record(demo, out_dir, setup=setup, url=url,
                                               viewport=tuple(config["web"]["viewport"]), locale=f"{language}-{region}")
        return _write(out_dir, platform, label, "raw.mp4", _relative(found, start_ms, scale))

    device, target, default_scale = prepare(platform, config, app, app_id, fresh)
    env = {"MAESTRO_APP_ID": app_id} if app_id else {}
    if setup:
        log(f"{LABELS[platform]}: preparing ({os.path.basename(setup)}), not recorded")
        maestro.run(setup, target, env, verbose=verbose)
    log(f"{LABELS[platform]}: recording {os.path.basename(demo)}")
    with device.recorder(raw) as recorder:
        result = maestro.run(demo, target, env, verbose=verbose)
    if not os.path.exists(raw) or os.path.getsize(raw) == 0:
        raise ReelError("The recording is empty.")
    found = maestro.attach_taps(result["actions"], result["taps"])
    actions = _relative(found, recorder.start_ms, result["scale"] or default_scale)
    if not actions:
        raise ReelError(f"{demo} has no visible actions (taps, swipes, typing) to show.")
    return _write(out_dir, platform, label, "raw.mp4", actions)
