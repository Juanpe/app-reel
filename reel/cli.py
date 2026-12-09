"""reel's command line."""
import argparse
import os
import re
import shutil
import subprocess
import sys

from . import ReelError, __version__, config as configuration, devices, maestro, render

SKILL = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "skills", "reel")


def _runs(cmd):
    """The first line a command prints, or None when it can't run (a missing tool, a shim with no version)."""
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    return ((proc.stdout or proc.stderr).strip().splitlines() or [""])[0]


def doctor(args):
    """Checks what each platform needs. Exit 1 if something required is missing."""
    rows, missing = [], False

    def check(name, ok, detail, needed=True, fix=""):
        nonlocal missing
        rows.append(("ok" if ok else ("MISSING" if needed else "-"), name, detail if ok else fix))
        missing |= needed and not ok

    ff = shutil.which("ffmpeg")
    version = ""
    if ff:
        first = subprocess.run(["ffmpeg", "-version"], capture_output=True, text=True).stdout.split("\n")[0]
        version = (re.search(r"version (n?[\d.]+)", first) or re.search(r"(\S+)", first)).group(1)
    major = int(re.match(r"n?(\d+)", version).group(1)) if re.match(r"n?\d+", version) else 0
    check("ffmpeg 7+", ff and major >= 7, version, fix="brew install ffmpeg")
    check("Chrome", render.chrome(), render.chrome() or "", fix="install Google Chrome or set CHROME")
    platforms = args.platforms.split(",") if args.platforms else ["ios", "android"]
    if "ios" in platforms or "android" in platforms:
        found = maestro.version()
        check("maestro", found, found or "", fix="mise use maestro (or https://maestro.dev)")
        java = _runs(["java", "-version"])
        check("java 17+", java, java or "", fix="mise use java@temurin-21")
    if "ios" in platforms:
        check("Xcode simulators", shutil.which("xcrun"), "xcrun", fix="install Xcode")
    if "android" in platforms:
        home = devices.android_home()
        check("Android SDK", home and devices.android_tool("emulator") and devices.android_tool("adb"), home or "",
              fix="install Android Studio, or set ANDROID_HOME")
    if "web" in platforms:
        check("node + npm", shutil.which("node") and shutil.which("npm"), shutil.which("node") or "", fix="install Node.js")
    if not args.quiet or missing:
        for status, name, detail in rows:
            print(f"{status:8} {name:18} {detail}")
    return 1 if missing else 0


def cmd_record(args):
    config = configuration.load(args.config)
    from . import record as recorder
    path = recorder.record(
        args.platform, args.demo, args.out, config, app=args.app, app_id=args.app_id, setup=args.setup,
        label=args.label, fresh=not args.keep_state, url=args.url, verbose=args.verbose)
    print(path)
    return 0


def cmd_prepare(args):
    from . import record as recorder
    config = configuration.load(args.config)
    _, target, _ = recorder.prepare(args.platform, config, app=args.app, app_id=args.app_id, fresh=not args.keep_state)
    print(target)
    return 0


def cmd_compose(args):
    from . import compose
    config = configuration.load(args.config)
    spec = configuration.load_spec(args.spec, config, args.clip)
    formats = args.formats.split(",") if args.formats else None
    for path in compose.compose(spec, config, args.out, formats):
        print(path)
    return 0


def skill(args):
    """Where the agent skill is, so a project's own skill can point at the installed copy."""
    print(os.path.join(SKILL, "SKILL.md"))
    return 0


def install_skill(args):
    home = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")
    target = os.path.join(args.dir or os.path.join(home, "skills"), "reel")
    os.makedirs(os.path.dirname(target), exist_ok=True)
    if os.path.islink(target) or os.path.exists(target):
        if not os.path.islink(target):
            raise ReelError(f"{target} exists and isn't a link reel made; move it away first.")
        os.unlink(target)
    os.symlink(SKILL, target)
    print(f"{target} -> {SKILL}")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="reel", description="Short videos of app changes.")
    parser.add_argument("--version", action="version", version=f"reel {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("doctor", help="check what recording and composing need")
    p.add_argument("--platforms", help="ios,android,web (default ios,android)")
    p.add_argument("--quiet", action="store_true", help="print only when something is missing")
    p.set_defaults(func=doctor)

    p = sub.add_parser("record", help="record one platform's demo")
    p.add_argument("--platform", required=True, choices=["ios", "android", "web"])
    p.add_argument("--demo", required=True, help="the flow to record (Maestro YAML, or a Playwright script for web)")
    p.add_argument("--setup", help="a flow that runs first, not recorded (sign in, open the screen)")
    p.add_argument("--app", help="the .app (iOS) or .apk (Android) to install first")
    p.add_argument("--app-id", help="bundle id / package; flows get it as ${MAESTRO_APP_ID}")
    p.add_argument("--url", help="web: the page to open")
    p.add_argument("--label", help="the name under the recording (default iPhone/Android/Web)")
    p.add_argument("--keep-state", action="store_true", help="don't reinstall the app or clear its data first")
    p.add_argument("--out", required=True, help="folder for raw.mp4 and timeline.json")
    p.add_argument("--config", help="reel.config.json (default: the nearest one up from here)")
    p.add_argument("--verbose", action="store_true")
    p.set_defaults(func=cmd_record)

    p = sub.add_parser("prepare", help="boot reel's device and install the app; prints the id for maestro --device")
    p.add_argument("--platform", required=True, choices=["ios", "android"])
    p.add_argument("--app")
    p.add_argument("--app-id")
    p.add_argument("--keep-state", action="store_true")
    p.add_argument("--config")
    p.set_defaults(func=cmd_prepare)

    p = sub.add_parser("compose", help="turn recordings into the finished videos")
    p.add_argument("spec", help="the video's JSON: title, steps, clips (timeline.json files)")
    p.add_argument("--out", required=True)
    p.add_argument("--clip", action="append", help="a timeline.json to use instead of the spec's clips (repeat, in order)")
    p.add_argument("--formats", help="pr,social-9x16,social-1x1,gif,cover,post (default: the config's)")
    p.add_argument("--config")
    p.set_defaults(func=cmd_compose)

    p = sub.add_parser("skill", help="print the path of the agent skill (SKILL.md) that comes with reel")
    p.set_defaults(func=skill)

    p = sub.add_parser("install-skill", help="link the agent skill into Claude Code's skills folder")
    p.add_argument("--dir", help="skills folder (default: $CLAUDE_CONFIG_DIR/skills or ~/.claude/skills)")
    p.set_defaults(func=install_skill)

    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except ReelError as error:
        print(f"reel: {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
