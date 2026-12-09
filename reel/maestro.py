"""Runs Maestro flows and reads what each action did and when, from Maestro's own output.

Secrets reach the flows only through MAESTRO_* environment variables (never the command line,
which other users can read with ps). Maestro copies those variables into its debug output, so it
always writes into a temporary folder that is deleted before returning.
"""
import datetime
import glob
import json
import os
import re
import shutil
import subprocess
import tempfile

from . import ReelError, read

# Maestro commands a viewer sees happen.
ACTIONS = {
    "tapOnElement": "tap",
    "tapOnPoint": "tap",
    "tapOnPointV2": "tap",
    "swipeCommand": "swipe",
    "scrollCommand": "swipe",
    "scrollUntilVisible": "swipe",
    "inputTextCommand": "type",
    "eraseTextCommand": "type",
    "backPressCommand": "back",
    "pressKeyCommand": "key",
}

_TAP_ELEMENT = re.compile(r"^(\d\d:\d\d:\d\d\.\d{3}) .*Tapping on element: .*?bounds=\[(-?\d+),(-?\d+)\]\[(-?\d+),(-?\d+)\]")
_TAP_POINT = re.compile(r"^(\d\d:\d\d:\d\d\.\d{3}) .*Tapping at \((\d+), (\d+)\)")
_GRID = re.compile(r"widthGrid=(\d+)")
_PIXELS = re.compile(r"widthPixels=(\d+)")


def environment(extra=None):
    env = dict(os.environ)
    env.setdefault("MAESTRO_CLI_NO_ANALYTICS", "1")
    env.setdefault("MAESTRO_DISABLE_UPDATE_CHECK", "1")
    env.update(extra or {})
    return env


_NOT_SECRET = {"MAESTRO_APP_ID", "MAESTRO_CLI_NO_ANALYTICS", "MAESTRO_DISABLE_UPDATE_CHECK"}


def redact(text, env):
    """Hides the values of MAESTRO_* variables (accounts, PINs) in text reel shows."""
    for name, value in env.items():
        if name.startswith("MAESTRO_") and name not in _NOT_SECRET and len(value) >= 3:
            text = text.replace(value, "•••")
    return text


def run(flow, device, env=None, verbose=False):
    """Runs one flow. Returns the parsed result; raises ReelError with Maestro's last lines if it fails."""
    work = tempfile.mkdtemp(prefix="reel-maestro-")
    try:
        cmd = ["maestro", "--device", device, "test", "--debug-output", os.path.join(work, "debug"),
               "--test-output-dir", os.path.join(work, "out"), os.path.abspath(flow)]
        full_env = environment(env)
        proc = subprocess.run(cmd, env=full_env, capture_output=True, text=True)
        output = redact(proc.stdout + proc.stderr, full_env)
        lines = [l for l in output.splitlines()
                 if l.strip() and not l.startswith("WARNING:") and not set(l.strip()) <= set("│╭╮╰╯─ ")]
        if verbose:
            print("\n".join(lines))
        if proc.returncode != 0:
            tail = "\n".join(l for l in lines if "Debug output" not in l and "/.maestro/" not in l)[-1500:]
            raise ReelError(f"Maestro failed running {flow}:\n{tail}")
        return parse(work)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def parse(work):
    commands = sorted(glob.glob(os.path.join(work, "out", "*", "*", "commands.json")))
    logs = glob.glob(os.path.join(work, "out", "*", "*", "logs", "maestro.log"))
    logs += glob.glob(os.path.join(work, "debug", "**", "maestro.log"), recursive=True)
    if not commands:
        raise ReelError("Maestro left no commands.json; can't tell when each step happened.")
    entries = json.loads(read(commands[-1]))
    log_text = ""
    for path in logs:
        with open(path, encoding="utf-8", errors="replace") as f:
            log_text += f.read()
    day = _first_day(entries)
    return {"actions": actions(entries), "taps": taps(log_text, day), "scale": scale(log_text)}


def actions(entries):
    """[{start_ms, end_ms, kind, long, label}] for the commands a viewer sees, in order."""
    result = []
    for entry in entries:
        name = next(iter(entry["command"]))
        kind = ACTIONS.get(name)
        meta = entry.get("metadata", {})
        if kind is None or meta.get("status") != "COMPLETED":
            continue
        body = entry["command"][name] or {}
        selector = body.get("selector") or {}
        label = selector.get("textRegex") or selector.get("idRegex") or body.get("text") or ""
        result.append({
            "start_ms": meta["timestamp"],
            "end_ms": meta["timestamp"] + meta.get("duration", 0),
            "kind": kind,
            "long": bool(body.get("longPress")),
            "label": label,
        })
    return result


def _first_day(entries):
    for entry in entries:
        ts = entry.get("metadata", {}).get("timestamp")
        if ts:
            return datetime.datetime.fromtimestamp(ts / 1000).date()
    return datetime.date.today()


def taps(log_text, day):
    """[{t_ms, x, y}] in Maestro's coordinates (points on iOS, pixels on Android)."""
    result = []
    for line in log_text.splitlines():
        m = _TAP_ELEMENT.match(line)
        if m:
            x0, y0, x1, y1 = (int(v) for v in m.groups()[1:])
            result.append({"t_ms": _ms(day, m.group(1)), "x": (x0 + x1) / 2, "y": (y0 + y1) / 2})
            continue
        m = _TAP_POINT.match(line)
        if m:
            # On Android "Tapping at" follows "Tapping on element" for the same tap; keep one.
            t = _ms(day, m.group(1))
            if result and abs(result[-1]["t_ms"] - t) < 1500:
                result[-1].update({"x": int(m.group(2)), "y": int(m.group(3)), "t_ms": t})
            else:
                result.append({"t_ms": t, "x": int(m.group(2)), "y": int(m.group(3))})
    return sorted(result, key=lambda tap: tap["t_ms"])


def scale(log_text):
    """Pixels per Maestro unit: 3 on most iPhones (points), 1 on Android (pixels)."""
    grid, pixels = _GRID.search(log_text), _PIXELS.search(log_text)
    if grid and pixels and int(grid.group(1)):
        return int(pixels.group(1)) / int(grid.group(1))
    return None


def _ms(day, clock):
    t = datetime.datetime.combine(day, datetime.datetime.strptime(clock, "%H:%M:%S.%f").time())
    return int(t.timestamp() * 1000)


def attach_taps(found_actions, found_taps):
    """Gives each tap-like action the tap that happened during it."""
    pool = list(found_taps)
    for action in found_actions:
        if action["kind"] != "tap":
            continue
        for tap in pool:
            if action["start_ms"] - 50 <= tap["t_ms"] <= action["end_ms"] + 50:
                action["tap"] = tap
                pool.remove(tap)
                break
    return found_actions


def version():
    try:
        out = subprocess.run(["maestro", "--version"], env=environment(), capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if out.returncode != 0:
        return None
    lines = [l for l in out.stdout.splitlines() if re.match(r"^\d+\.\d+", l.strip())]
    return lines[-1].strip() if lines else None
