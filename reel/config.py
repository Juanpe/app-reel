"""Per-project settings (reel.config.json) and the per-video spec."""
import copy
import json
import os

from . import ReelError

DEFAULTS = {
    "language": "en",
    "region": "US",
    "brand": {
        "logo": None,
        "accent": "#2563EB",
        "ink": "#111111",
        "paper": "#FFFFFF",
        "canvas": "#F4F4F5",
        "muted": "#9E9E9E",
        "fonts": {},
    },
    "texts": {"kicker": "New", "outro": "Available now", "post_footer": ""},
    "formats": ["pr", "social-9x16", "social-1x1", "gif", "cover", "post"],
    "social_clip": 0,
    "devices": {"ios": "iPhone 17", "android_avd": "reel_pixel", "android_device": "pixel_7"},
    "web": {"viewport": [1280, 800]},
    "templates": None,
}
FORMATS = ("pr", "social-9x16", "social-1x1", "gif", "cover", "post")


def _merge(base, extra):
    for key, value in extra.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _merge(base[key], value)
        else:
            base[key] = value
    return base


def find(start=None):
    path = os.path.abspath(start or os.getcwd())
    while True:
        candidate = os.path.join(path, "reel.config.json")
        if os.path.exists(candidate):
            return candidate
        parent = os.path.dirname(path)
        if parent == path:
            return None
        path = parent


def load(path=None):
    """The project's settings over the defaults, with file paths made absolute."""
    config = copy.deepcopy(DEFAULTS)
    path = path or find()
    if not path:
        return config
    with open(path, encoding="utf-8") as f:
        _merge(config, json.load(f))
    root = os.path.dirname(os.path.abspath(path))
    brand = config["brand"]
    if brand.get("logo"):
        brand["logo"] = os.path.join(root, brand["logo"])
    brand["fonts"] = {k: os.path.join(root, v) for k, v in brand.get("fonts", {}).items()}
    if config.get("templates"):
        config["templates"] = os.path.join(root, config["templates"])
    unknown = set(config["formats"]) - set(FORMATS)
    if unknown:
        raise ReelError(f"Unknown formats in {path}: {', '.join(sorted(unknown))} (known: {', '.join(FORMATS)})")
    return config


def load_spec(path, config, clips=None):
    """A video: title, steps, clips (timeline.json files, or given on the command line), optional
    kicker, outro and post text."""
    with open(path, encoding="utf-8") as f:
        spec = json.load(f)
    root = os.path.dirname(os.path.abspath(path))
    spec["clips"] = [os.path.abspath(c) for c in clips] if clips else [os.path.join(root, c) for c in spec.get("clips", [])]
    for key in ("title", "steps", "clips"):
        if not spec.get(key):
            raise ReelError(f"{path} needs «{key}»" + (" (or --clip)" if key == "clips" else "") + ".")
    spec.setdefault("kicker", config["texts"]["kicker"])
    spec.setdefault("outro", config["texts"]["outro"])
    return spec
