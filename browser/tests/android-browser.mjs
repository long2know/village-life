import assert from "node:assert/strict";
import { readFile, realpath } from "node:fs/promises";
import { until, withChrome } from "./chrome.mjs";

const local = "http://127.0.0.1:8782/";
const [address = `${local}?landscape=1`, argument, extra] = process.argv.slice(2);
const auto = address === "--install-link";
const hosted = address === "--hosted";
const file = auto || hosted ? undefined : argument;
const url = auto && argument && !argument.includes("#") ? (await readFile(argument, "utf8")).trim()
  : hosted ? argument ?? local : address;
const loopback = /^http:\/\/(?:127\.0\.0\.1|localhost|\[::1\]):\d+(?:\/[\w-][\w.-]*)*\/?(?:\?landscape=1)?$/;
if (extra !== undefined || !loopback.test(url.split("#")[0]) || !URL.canParse(url) ||
    url.includes("#") !== auto || (file && !file.endsWith(".apk"))) {
  throw new Error("Usage: node tests/android-browser.mjs [URL [app.apk] | --install-link PATH | --hosted [URL]]");
}
const page = new URL(url);
if (!page.pathname.endsWith("/")) page.pathname += "/";
const start = new URL(page);
start.searchParams.set("start", "1");
const landscape = hosted || auto || page.searchParams.has("landscape");

await withChrome(async ({ call, run, errors, paths }) => {
  async function startup(expected) {
    await until(async () => {
      const action = await run(`document.querySelector("#left[data-startup]")?.dataset.startup`);
      if (!action) return false;
      if (action === "failed") throw new Error(await run("document.querySelector('#landscape-status').textContent"));
      assert.equal(action, expected, "Unexpected phone startup action.");
      return true;
    }, `Android did not report ${expected} on startup.`, 360_000);
  }

  if (landscape) {
    await call("Emulation.setDeviceMetricsOverride", { width: 1920, height: 1080, deviceScaleFactor: 1, mobile: false });
  }
  await call("Page.navigate", { url: start.href });
  let stage;
  try {
    await until(async () => {
      const boot = await run(`globalThis.android && ({
        stage: android.state.stage, checked: android.marks.screen_checked,
        touch: android.marks.touchable, frames: android.facts.pictures,
        screen: android.facts.screenCheck, layout: document.querySelector("#left")?.dataset.landscape
      })`);
      if (!boot) return false;
      stage = boot.stage;
      if (/not started|failed|exited|panic|download stopped/i.test(stage)) throw new Error(stage);
      if (boot.checked != null) assert(boot.screen?.pass, boot.screen?.why ?? "Guest screen check failed.");
      if (boot.layout === "failed") throw new Error(await run("document.querySelector('#landscape-status').textContent"));
      if (landscape && boot.layout !== "ready") return false;
      return stage.includes("running") && boot.checked != null && boot.touch != null && boot.frames > 0;
    }, "Android did not present a checked, touch-ready home screen.", 120_000);
  } catch (error) {
    error.message += ` Last boot state: ${stage ?? "unavailable"}. ${errors.join("; ")}`;
    throw error;
  }
  await startup(auto || hosted ? "installing" : "idle");
  assert(await run("crossOriginIsolated && typeof WebAssembly.Suspending === 'function'"));
  assert.equal(await run("!!android.marks.wisp_connected"), false, "Unexpected guest network relay.");
  const display = await run(`(() => {
    const c = document.querySelector('#fb');
    if (!c?.checkVisibility()) return null;
    const viewport = c.closest(".android-screen").getBoundingClientRect();
    const canvas = c.getBoundingClientRect();
    const top = Math.round((viewport.top - canvas.top) * c.height / canvas.height);
    const height = Math.round(viewport.height * c.height / canvas.height);
    const pixels = c.getContext("2d").getImageData(0, top, c.width, height).data;
    const sample = new Set();
    for (let i = 0; i < pixels.length; i += 4 * 113)
      sample.add((pixels[i] << 16) | (pixels[i + 1] << 8) | pixels[i + 2]);
    return { colors: sample.size, width: c.width, height, top, physicalHeight: c.height };
  })()`);
  assert(display?.colors > 32, "Android has not drawn a usable framebuffer.");
  const { width, height, top, physicalHeight } = display;
  assert.equal(width > height, landscape);
  assert(Math.abs(top * 2 + height - physicalHeight) <= 1, "Display does not align with the touch surface.");
  if (landscape) {
    const layout = await run(`(() => {
      const button = document.querySelector("#landscape-toggle");
      const panel = document.querySelector("#android-column");
      const screen = document.querySelector(".android-screen");
      if (!button?.checkVisibility() || !panel.checkVisibility()) return null;
      const before = screen.clientWidth;
      button.click();
      const rect = screen.getBoundingClientRect();
      const hidden = !panel.checkVisibility() && button.checkVisibility() && !document.fullscreenElement;
      const handle = button.getBoundingClientRect();
      button.click();
      return { before, hidden, width: rect.width, height: rect.height,
        reachable: handle.left >= rect.right && handle.right <= innerWidth,
        restored: panel.checkVisibility() && screen.clientWidth === before };
    })()`);
    assert(layout?.hidden && layout.reachable && layout.restored, "Windowed controls must hide and reopen.");
    assert(layout.width > Math.max(width, layout.before), "The phone should grow beyond its native width.");
    assert(Math.abs(layout.height - layout.width * height / width) < 1, "Resizing stretched the phone.");
  }
  if (landscape && !hosted) {
    const wm = await run(`(async () => {
      const read = async command => (await vm.exec("wm", [command], { signal: AbortSignal.timeout(10000) })).stdout;
      return [await read("size"), await read("get-ignore-orientation-request")];
    })()`);
    assert(wm[0].includes(`Override size: ${width}x${height}`), "Visible crop differs from Android's window.");
    assert.match(wm[1], /ignoreOrientationRequest true/);
    const point = await run(`(() => {
      const screen = document.querySelector("#fb");
      const rect = screen.closest(".android-screen").getBoundingClientRect();
      const times = [];
      screen.addEventListener("pointerdown", () => times.push(performance.now()), { once: true });
      screen.addEventListener("pointerup", () => times.push(performance.now()), { once: true });
      globalThis.testTap = times;
      return { x: rect.left + rect.width / 2, y: rect.top + rect.height / 2 };
    })()`);
    for (const type of ["mousePressed", "mouseReleased"]) {
      await call("Input.dispatchMouseEvent", { type, ...point, button: "left", clickCount: 1 });
    }
    await until(() => run("testTap.length === 2"), "The guest did not receive a complete tap.");
    assert(await run("testTap[1] - testTap[0] >= 250"), "A short tap can be lost between emulated frames.");
  }
  console.log(`PASS: Android VM restored in Chrome, ${width}x${height} display and touch ready.`, stage);

  if (file) {
    const { root } = await call("DOM.getDocument");
    const { nodeId } = await call("DOM.querySelector", { nodeId: root.nodeId, selector: "#apkfile" });
    assert(nodeId, "Guest app installer is missing.");
    await call("DOM.setFileInputFiles", { nodeId, files: [await realpath(file)] });
  }
  if (file || auto || hosted) {
    await until(async () => {
      const problem = await run("document.querySelector('#landscape-status[role=alert]')?.textContent");
      if (problem) throw new Error(problem);
      const result = await run("globalThis.android?.apk.at(-1)?.result");
      if (!result || result === "running") return false;
      assert.equal(result, "opened", `Guest installer returned ${result}`);
      return true;
    }, "The disposable guest did not open the selected app.", 600_000);
    console.log("PASS: Android reported the selected APK installed and its launcher activity opened.");
  }
  if (hosted) {
    const game = "com.playdemic.villagelife.android";
    async function foreground() {
      const { exitCode, stdout } = await run(`vm.exec("dumpsys", ["activity", "activities"],
        { signal: AbortSignal.timeout(15000) })`);
      assert.equal(exitCode, 0, "Could not inspect the foreground Android activity.");
      return stdout.match(/\b(?:topResumedActivity|mResumedActivity|ResumedActivity)\s*[:=]\s*ActivityRecord\{[^\n]*?\s([\w.]+)\//)?.[1];
    }
    const expectGame = () => until(async () => await foreground() === game,
      "Village Life did not become Android's resumed activity.", 60_000);
    async function click(selector) {
      await until(() => run(`(() => {
        const button = document.querySelector(${JSON.stringify(selector)});
        if (!button?.checkVisibility() || button.disabled) return false;
        button.click();
        return true;
      })()`), `Could not click ${selector}.`, 60_000);
    }

    assert.equal(await run("android.apk[0].pkg"), game);
    assert.equal(await run("android.apk.length"), 1);
    await expectGame();
    // Leave the game before it loads GPU textures that the phone cannot snapshot.
    await click("#row-home");
    await until(async () => {
      const current = await foreground();
      return current && current !== game;
    }, "Village Life was still in the foreground after Home.");
    await click("#row-save");
    await until(async () => {
      const outcome = await run("android.facts.phoneSaves?.at(-1)?.outcome");
      if (!outcome || outcome === "saving") return false;
      assert.equal(outcome, "saved", await run("android.state.save"));
      return true;
    }, "The installed phone was not saved.", 300_000);

    await call("Page.navigate", { url: "about:blank" });
    await until(() => run(`location.href === "about:blank"`), "Did not leave the saved phone.");
    await call("Page.navigate", { url: page.href });
    await click("#continue-saved");
    await startup("launched");
    assert.equal(await run("android.facts.continue?.outcome"), "continued");
    assert.equal(await run("document.querySelector('#left').dataset.landscape"), "ready");
    await expectGame();
    assert.equal(await run("android.apk.length"), 0, "Continue reinstalled the game.");
    console.log("PASS: Continue reopened Village Life without reinstalling.");
  }
  assert(await run("!location.hash"), "Private link was not removed from the address bar.");
  const apk = hosted ? "game.apk" : auto ? "local-install.apk" : null;
  assert.deepEqual(paths.filter(path => /\.apk$/i.test(path)), apk ? [page.pathname + apk] : []);
  // Chrome may probe for a favicon at the origin root without any page reference.
  assert.deepEqual(paths.filter(path => path.startsWith("/") && path !== "/favicon.ico" &&
    !path.startsWith(page.pathname)), [], "Android requested resources outside the configured base path.");
  assert.equal(await run("!!android.marks.wisp_connected"), false);
  assert.deepEqual(errors, []);
});
