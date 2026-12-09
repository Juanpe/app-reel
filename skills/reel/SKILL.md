---
name: reel
description: Record a short promo-style video of a change in an app (iOS simulator, Android emulator or web) and produce it for a pull request (16:9, platforms side by side) and for social media (9:16, 1:1, GIF, cover and post text), with the project's brand. Use when the user asks for a video, demo, reel or promo of a change, a feature or a fix, or to show a change working in a pull request or on social media.
---

# Videos of a change with reel

`reel` records an app with Maestro (iOS, Android) or Playwright (web) and turns the recording into
short videos: the waits cut, every platform in step, a marker for each gesture (tap, double tap,
long press, swipe), a caption per step,
and the brand's intro and outro. Run `reel --help` and `reel <command> --help` for every option.

If the project has its own skill or a Makefile target for videos (for example `make video`), use
that: it knows the project's devices, accounts and build. This skill is the general method.

## 1. Check the tools

`reel doctor --platforms ios,android` (add `web` when needed). Fix what it says is missing before
going on. A `reel.config.json` at the project root sets the language, the brand (logo, colours,
fonts) and the formats; without one reel uses neutral defaults in English.

## 2. Decide what the video shows

- One change, one video: what changes for the person using the app, in 2 to 6 steps.
- Write the steps in the video's language, as the user would say them ("Mantén pulsada una mesa
  con cuenta", not "longPressOn table"). They become the captions and the post.
- Each visible action in the demo (a tap, long press, swipe, typing) starts the next step's caption.
  A last caption without an action shows the result.

## 3. Write the flows

Two flows per platform, so nothing but the change is on camera:

- `setup`: everything before (sign in, open the screen, create the data). Not recorded.
- `demo`: only the change. Recorded.

Maestro (iOS and Android share the same YAML):
- `appId: ${MAESTRO_APP_ID}`: reel passes the id given with `--app-id`.
- Secrets come from `MAESTRO_*` environment variables (`${MAESTRO_DEMO_PIN}`); never put them in
  the flow or on the command line. reel deletes Maestro's debug output, which copies them, and
  hides their values in the errors it prints. A secret typed one key at a time still shows in
  each tap's description: give those taps and the `runFlow` around them a `label:`.
- Use the gesture the user would: `tapOn`, `doubleTapOn`, `longPressOn`, `swipe` (direction, or
  `start`/`end` as percentages), `scroll`. Each gets its own marker in the video; typing gets none.
- Tap by the text the user sees (it's what the video shows). Use a regex where needed: `27,00.€`
  for a no-break space, `OK|Ok` across platforms. When the same text is on screen twice, narrow
  it with `below:`, `above:` or `childOf:`.
- Wait for results with `extendedWaitUntil: {visible: …}` rather than fixed sleeps; reel cuts the
  waits anyway.
- reel installs the app fresh (`--keep-state` to skip) and sets the device language, so flows
  don't need `clearState` or language arguments.
- Data the flow creates must look real (names, products, amounts); never test names like
  "Prueba" or "Test".

Web (Playwright, CommonJS module): `module.exports = async ({ page, tap, doubleTap, press, swipe, step, env }) => { … }`.
`tap(locator, label)`, `doubleTap(locator, label)`, `press(locator, label, ms)` and
`swipe({x, y}, {x, y}, label, ms)` run the gesture and mark it; `step(label, fn)` wraps any other
visible action (typing, a key), with no marker.

## 4. Record and compose

```bash
reel record --platform ios --app App.app --app-id com.example.app \
  --setup flows/x/setup.yaml --demo flows/x/demo.yaml --out out/x/ios
reel record --platform android --app app.apk --app-id com.example.app \
  --setup flows/x/setup.yaml --demo flows/x/demo.yaml --out out/x/android
reel compose flows/x/video.json --clip out/x/ios/timeline.json --clip out/x/android/timeline.json --out out/x
```

`video.json`: `{"title": "…", "steps": ["…"], "kicker": "…", "outro": "…", "post": "…"}` (kicker,
outro and post are optional; the config's texts are the default). Record one platform after the
other: two Maestro runs at once interfere.

## 5. Look at it before handing it over

Extract a contact sheet and read it:
`ffmpeg -i out/x/pr.mp4 -vf "fps=2,scale=480:-1,tile=4x5" -frames:v 1 sheet.png`.
Check that each caption matches what's on screen, the gesture markers land on the right element,
nothing private shows (real customers, tokens, the developer's own account), and the result step
is long enough to see. Re-record when a flow raced the app (a menu closed early, a spinner in the
middle).

## 6. Hand it over

- Pull request: `pr.mp4`. `gh pr create|edit --attach <file>` (gh 2.99+) uploads it like a
  drag-and-drop: an inline player, visible to whoever can see the repository; 10 MB on GitHub Free,
  100 MB on paid plans. To place it in a section, put `![Video](<path relative to the body file>)`
  alone in its paragraph in `--body-file`; otherwise it goes at the end.
- Social media: `social-9x16.mp4` (reels, TikTok, Shorts), `social-1x1.mp4`, `cover.png` and
  `post.txt`. Hand the files to the user; never post anything yourself.

`reel install-skill` links this skill into `$CLAUDE_CONFIG_DIR/skills` (or `~/.claude/skills`);
`reel skill` prints where the installed copy is.
