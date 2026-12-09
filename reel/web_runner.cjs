// Runs a web demo with Playwright and records it with Chrome's screencast (frames as JPEG, written
// to outDir/frames; reel turns them into a video with ffmpeg, so Playwright's own ffmpeg isn't needed). Called by reel (reel/web.py), configured through
// the REEL_WEB environment variable (JSON). Prints the timeline as JSON on its last line.
//
// A setup or demo script is a CommonJS module exporting an async function that receives
// { page, tap, step, env }:
//   tap(locator, label?)    clicks the element and remembers where, for the touch circle
//   step(label, fn)         runs fn as one visible action (typing, scrolling, a key...)
// The setup runs first in a context that isn't recorded; its cookies and storage carry over.
const fs = require("fs");
const path = require("path");
const { createRequire } = require("module");

const cfg = JSON.parse(process.env.REEL_WEB);
const { chromium } = createRequire(path.join(cfg.playwrightDir, "package.json"))("playwright");

function helpers(page, actions) {
  const tap = async (locator, label) => {
    const target = typeof locator === "string" ? page.getByText(locator, { exact: true }) : locator;
    await target.first().waitFor({ state: "visible" });
    const box = await target.first().boundingBox();
    const start = Date.now();
    await target.first().click();
    actions.push({ start_ms: start, end_ms: Date.now(), kind: "tap", long: false, label: label || String(locator),
      tap: box ? { t_ms: start, x: box.x + box.width / 2, y: box.y + box.height / 2 } : undefined });
    await page.waitForLoadState("networkidle").catch(() => {});
  };
  const step = async (label, fn) => {
    const start = Date.now();
    await fn();
    actions.push({ start_ms: start, end_ms: Date.now(), kind: "step", long: false, label });
  };
  return { tap, step };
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
