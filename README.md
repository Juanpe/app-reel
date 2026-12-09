# reel

Short promo-style videos of app changes, recorded on the iOS simulator, the Android emulator or a
web page, ready for a pull request and for social media.

- **Record** with [Maestro](https://maestro.dev) (one YAML flow for iOS and Android) or Playwright
  (web). A setup flow runs off camera (sign in, open the screen); only the demo is recorded, on
  reel's own simulator and emulator, in the video's language, with a clean status bar (9:41).
- **Compose** with ffmpeg: the waits are cut, the platforms are lined up step by step, every
  gesture gets its own marker (a tap pops a ring, a double tap two, a long press fills a ring
  while it holds, a swipe leaves a trail), every step a caption, and the brand's intro and outro go around it.
- **Formats:** `pr.mp4` (16:9, platforms side by side with the steps), `social-9x16.mp4`,
  `social-1x1.mp4`, `pr.gif`, `cover.png` and `post.txt`.

## Install

With [mise](https://mise.jdx.dev): `mise use "github:Juanpe/app-reel@0.1.4"`. Or clone the repo
and put `bin/` on your PATH. It's Python 3.9+ with only the standard library, and needs:

| For | Needs |
| --- | --- |
| Composing | ffmpeg 7+, Google Chrome (titles and frames are HTML) |
| iOS | Xcode with an iOS simulator runtime, Maestro, Java 17+ |
| Android | Android SDK (emulator, a system image, cmdline-tools), Maestro, Java 17+ |
| Web | Node.js (reel installs Playwright into `~/.cache/reel`) |

`reel doctor --platforms ios,android,web` says what's missing.

## Use

```bash
reel record --platform ios --app build/App.app --app-id com.example.app \
  --setup flows/checkout/setup.yaml --demo flows/checkout/demo.yaml --out out/checkout/ios
reel record --platform android --app build/app.apk --app-id com.example.app \
  --setup flows/checkout/setup.yaml --demo flows/checkout/demo.yaml --out out/checkout/android
reel compose flows/checkout/video.json \
  --clip out/checkout/ios/timeline.json --clip out/checkout/android/timeline.json --out out/checkout
```

`video.json` holds the title and one caption per step:

```json
{"title": "Pay from the table's menu", "steps": ["Long-press a table", "Tap «Pay»", "The payment opens"]}
```

Web demos are CommonJS modules that get `{ page, tap, doubleTap, press, swipe, step, env }`; the
helpers mark each gesture (see the top of `reel/web_runner.cjs`).

Flows get the app id as `${MAESTRO_APP_ID}` and secrets as `MAESTRO_*` environment variables;
reel deletes Maestro's debug output, which copies them. The agent skill in
[`skills/reel/SKILL.md`](skills/reel/SKILL.md) explains how to write flows that record well;
`reel install-skill` links it into Claude Code, and `reel skill` prints where it is.

## Configure

`reel.config.json` at the project root (every key optional):

```json
{
  "language": "es", "region": "ES",
  "brand": {"logo": "assets/logo.png", "accent": "#FF592F", "ink": "#212121", "paper": "#FFFFFF",
            "canvas": "#F4F4F4", "muted": "#9E9E9E",
            "fonts": {"regular": "…ttf", "medium": "…", "semibold": "…", "bold": "…", "mono": "…"}},
  "texts": {"kicker": "New", "outro": "Available now", "post_footer": "#myapp"},
  "formats": ["pr", "social-9x16", "social-1x1", "gif", "cover", "post"],
  "social_clip": 0,
  "devices": {"ios": "iPhone 17", "android_avd": "reel_pixel", "android_device": "pixel_7"},
  "web": {"viewport": [1280, 800]},
  "templates": "reel-templates"
}
```

`templates` names a folder with a `style.css` added after reel's and, optionally, a `card.html`
for the intro and outro (`$logo $kicker $title $kind $width $height`).

## Develop

`python3 -m unittest discover -s tests -t .` (the compose test needs ffmpeg and Chrome).
`scripts/package.sh` builds the release tarball mise installs.

MIT licensed.
