"""Still images (title cards, frames around the recordings, captions, the touch circle) drawn as HTML
and captured with headless Chrome. ffmpeg builds often lack drawtext/libass, and HTML gives the
brand's fonts and layout for free.

A project can restyle them: `templates` in reel.config.json names a folder whose `style.css` is
added after the base style and whose `card.html` (string.Template: $logo $kicker $title $kind
$width $height) replaces the intro and outro card.
"""
import html
import os
import shutil
import string
import subprocess

from . import ReelError, gestures, read

HERE = os.path.dirname(os.path.abspath(__file__))
CHROME_PATHS = (
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
)


def chrome():
    found = os.environ.get("CHROME")
    if found:
        return found
    for path in CHROME_PATHS:
        if os.path.exists(path):
            return path
    for name in ("google-chrome", "chromium", "chromium-browser"):
        if shutil.which(name):
            return shutil.which(name)
    return None


def esc(text):
    return html.escape(str(text))



class Renderer:
    def __init__(self, config, work):
        self.config, self.work, self.count = config, work, 0
        self._css = None
        self.brand = config["brand"]
        self.chrome = chrome()
        if not self.chrome:
            raise ReelError("Google Chrome (or Chromium) is needed to draw titles and frames; set CHROME to its binary.")

    def css(self):
        if self._css is None:
            self._css = self._build_css()
        return self._css

    def _build_css(self):
        fonts = self.brand.get("fonts", {})
        faces = ""
        for key, weight in (("regular", 400), ("medium", 500), ("semibold", 600), ("bold", 700)):
            if fonts.get(key):
                faces += f"@font-face{{font-family:Brand;src:url('file://{fonts[key]}');font-weight:{weight}}}"
        if fonts.get("mono"):
            faces += f"@font-face{{font-family:BrandMono;src:url('file://{fonts['mono']}')}}"
        b = self.brand
        base = read(os.path.join(HERE, "templates", "base.css"))
        css = faces + string.Template(base).safe_substitute(
            accent=b["accent"], ink=b["ink"], paper=b["paper"], canvas=b["canvas"], muted=b["muted"])
        extra = self._template("style.css")
        return css + (read(extra) if extra else "")

    def _template(self, name):
        folder = self.config.get("templates")
        path = folder and os.path.join(folder, name)
        return path if path and os.path.exists(path) else None

    def png(self, markup, width, height, name=None):
        self.count += 1
        name = name or f"still{self.count}"
        page = os.path.join(self.work, f"{name}.html")
        out = os.path.join(self.work, f"{name}.png")
        with open(page, "w") as f:
            f.write(f"<!doctype html><meta charset=utf-8><style>{self.css()}</style>"
                    f"<body style='width:{width}px;height:{height}px'>{markup}</body>")
        proc = subprocess.run([self.chrome, "--headless=new", "--disable-gpu", "--hide-scrollbars",
                               "--force-device-scale-factor=1", "--allow-file-access-from-files",
                               "--default-background-color=00000000", "--virtual-time-budget=2000",
                               f"--window-size={width},{height}", f"--screenshot={out}", f"file://{page}"],
                              capture_output=True, text=True)
        if proc.returncode != 0 or not os.path.exists(out):
            raise ReelError(f"Chrome couldn't draw {name}:\n{proc.stderr.strip()[-500:]}")
        return out

    def logo(self, width):
        logo = self.brand.get("logo")
        return f"<img class=logo src='file://{logo}' style='width:{width}px'>" if logo else ""

    def card(self, kind, kicker, title, width, height):
        """The intro (kind=intro) or outro (kind=outro) card."""
        portrait = height > width
        logo = self.logo(int(width * (0.34 if portrait else 0.2)))
        custom = self._template("card.html")
        if custom:
            markup = string.Template(read(custom)).safe_substitute(
                logo=logo, kicker=esc(kicker), title=esc(title), kind=kind, width=width, height=height)
        else:
            size = int(width * (0.085 if portrait else 0.05)) if kind == "intro" else int(width * (0.07 if portrait else 0.04))
            pill = (f"<div class=kicker style='font-size:{int(width * (0.04 if portrait else 0.022))}px'>{esc(kicker)}</div>"
                    if kicker and kind == "intro" else "")
            markup = (f"<div class='card {kind}'>{logo}<div>{pill}"
                      f"<h1 style='font-size:{size}px;max-width:{int(width * 0.82)}px'>{esc(title)}</h1></div></div>")
        return self.png(markup, width, height, f"{kind}-{width}x{height}")

    def sprite(self, frames, width, height, name):
        """Draws frames (HTML, each positioned inside a width x height cell) as one sprite sheet,
        gestures.COLUMNS cells wide. Returns (path, width, height, frame count)."""
        rows = -(-len(frames) // gestures.COLUMNS)
        cells = "".join(f"<div class=gcell style='width:{width}px;height:{height}px'>{frame}</div>" for frame in frames)
        markup = f"<div class=sprite style='width:{width * gestures.COLUMNS}px'>{cells}</div>"
        path = self.png(markup, width * gestures.COLUMNS, height * rows, name)
        return path, width, height, len(frames)
