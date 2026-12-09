// Runs a web demo with Playwright and records it with Chrome's screencast (frames as JPEG, written
// to outDir/frames; reel turns them into a video with ffmpeg, so Playwright's own ffmpeg isn't needed). Called by reel (reel/web.py), configured through
// the REEL_WEB environment variable (JSON). Prints the timeline as JSON on its last line.
//
// A setup or demo script is a CommonJS module exporting an async function that receives
// { page, tap, doubleTap, press, swipe, step, env }:
//   tap(locator, label?)              clicks the element and marks the tap
//   doubleTap(locator, label?)        double-clicks it, marked as a double tap
//   press(locator, label?, ms?)       holds it (800 ms), marked as a long press
//   swipe({x,y}, {x,y}, label?, ms?)  drags between two points (CSS pixels), marked as a swipe
//   step(label, fn)                   runs fn as one visible action with no marker (typing, a key)
// The setup runs first in a context that isn't recorded; its cookies and storage carry over.
const fs = require("fs");
const path = require("path");
const { createRequire } = require("module");

const cfg = JSON.parse(process.env.REEL_WEB);
const { chromium } = createRequire(path.join(cfg.playwrightDir, "package.json"))("playwright");

// A pause after each gesture, as a person makes, so each step has its own moment on the video.
const SETTLE_MS = 500;

function helpers(page, actions) {
  const locate = (locator) => (typeof locator === "string" ? page.getByText(locator, { exact: true }) : locator).first();
  const centre = (box) => (box ? { x: box.x + box.width / 2, y: box.y + box.height / 2 } : undefined);
  // One visible gesture on an element: waits for it, runs it, remembers where and which.
  const onElement = (gesture, run) => async (locator, label, ...args) => {
    const target = locate(locator);
    await target.waitFor({ state: "visible" });
    const point = centre(await target.boundingBox());
    const start = Date.now();
    await run(target, point, ...args);
    actions.push({ start_ms: start, end_ms: Date.now(), kind: "tap", gesture, long: gesture === "long",
      label: label || String(locator), tap: point ? { t_ms: start, ...point } : undefined });
    await page.waitForLoadState("networkidle").catch(() => {});
    await page.waitForTimeout(SETTLE_MS);
  };
  const tap = onElement("tap", (target) => target.click());
  const doubleTap = onElement("double", (target) => target.dblclick());
  const press = onElement("long", async (target, point, ms = 800) => {
    await page.mouse.move(point.x, point.y);
    await page.mouse.down();
    await page.waitForTimeout(ms);
    await page.mouse.up();
  });
  // A drag from one point to another (CSS pixels), as a finger would swipe.
  const swipe = async (from, to, label, ms = 400) => {
    const start = Date.now();
    await page.mouse.move(from.x, from.y);
    await page.mouse.down();
    const steps = Math.max(8, Math.round(ms / 16));
    for (let i = 1; i <= steps; i++) {
      await page.mouse.move(from.x + ((to.x - from.x) * i) / steps, from.y + ((to.y - from.y) * i) / steps);
      await page.waitForTimeout(ms / steps);
    }
    await page.mouse.up();
    actions.push({ start_ms: start, end_ms: Date.now(), kind: "swipe", gesture: "swipe", long: false, label: label || "swipe",
      path_units: "abs", path: [[from.x, from.y], [to.x, to.y]], move: ms / 1000 });
    await page.waitForTimeout(SETTLE_MS);
  };
  const step = async (label, fn) => {
    const start = Date.now();
    await fn();
    actions.push({ start_ms: start, end_ms: Date.now(), kind: "step", long: false, label });
  };
  return { tap, doubleTap, press, swipe, step };
}

(async () => {
  const browser = await chromium.launch(cfg.channel ? { channel: cfg.channel } : {});
  const base = { viewport: cfg.viewport, locale: cfg.locale, colorScheme: cfg.colorScheme || "light", deviceScaleFactor: 2 };
  let storageState;
  if (cfg.setup) {
    const context = await browser.newContext(base);
    const page = await context.newPage();
    if (cfg.url) await page.goto(cfg.url);
    await require(path.resolve(cfg.setup))({ page, env: process.env, ...helpers(page, []) });
    storageState = await context.storageState();
    await context.close();
  }
  const context = await browser.newContext({ ...base, storageState });
  const page = await context.newPage();
  const actions = [];
  if (cfg.url) await page.goto(cfg.url, { waitUntil: "networkidle" });

  const framesDir = path.join(cfg.outDir, "frames");
  fs.mkdirSync(framesDir, { recursive: true });
  const frames = [];
  const cdp = await context.newCDPSession(page);
  cdp.on("Page.screencastFrame", async ({ data, metadata, sessionId }) => {
    const file = path.join(framesDir, `${String(frames.length).padStart(5, "0")}.jpg`);
    fs.writeFileSync(file, Buffer.from(data, "base64"));
    frames.push({ file, t_ms: Math.round(metadata.timestamp * 1000) });
    await cdp.send("Page.screencastFrameAck", { sessionId }).catch(() => {});
  });
  await cdp.send("Page.startScreencast", { format: "jpeg", quality: 92, everyNthFrame: 1,
    maxWidth: cfg.viewport.width * 2, maxHeight: cfg.viewport.height * 2 });
  await page.waitForTimeout(600);
  await require(path.resolve(cfg.demo))({ page, env: process.env, ...helpers(page, actions) });
  await page.waitForTimeout(1200);
  await cdp.send("Page.stopScreencast");
  await context.close();
  await browser.close();
  if (!frames.length) throw new Error("Chrome sent no frames.");
  console.log(JSON.stringify({ frames, start_ms: frames[0].t_ms, end_ms: Date.now(), actions }));
})().catch((error) => {
  console.error(error && error.stack ? error.stack : String(error));
  process.exit(1);
});
