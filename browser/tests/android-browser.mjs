import assert from "node:assert/strict";
import { readFile, realpath } from "node:fs/promises";
import { until, withChrome } from "./chrome.mjs";

const [address = "http://127.0.0.1:8782/?landscape=1", file] = process.argv.slice(2);
const auto = address === "--install-link";
const url = auto && file ? (await readFile(file, "utf8")).trim() : address;
if (!/^http:\/\/127\.0\.0\.1:\d+\/?(\?landscape=1)?$/.test(url.split("#")[0]) ||
    url.includes("#") !== auto || (!auto && file && !file.endsWith(".apk"))) {
  throw new Error("Usage: node tests/android-browser.mjs [http://127.0.0.1:PORT/[?landscape=1] [app.apk] | --install-link PATH]");
}
const page = new URL(url);
page.searchParams.set("start", "1");
const landscape = page.searchParams.has("landscape");

await withChrome(async ({ call, run, errors, paths }) => {
  await call("Page.navigate", { url: page.href });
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

  if (file && !auto) {
    const { root } = await call("DOM.getDocument");
    const { nodeId } = await call("DOM.querySelector", { nodeId: root.nodeId, selector: "#apkfile" });
    assert(nodeId, "Guest app installer is missing.");
    await call("DOM.setFileInputFiles", { nodeId, files: [await realpath(file)] });
  }
  if (file) {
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
  assert(await run("!location.hash"), "Private link was not removed from the address bar.");
  assert.equal(paths.filter(path => path === "/local-install.apk").length, auto ? 1 : 0);
  assert.equal(await run("!!android.marks.wisp_connected"), false);
  assert.deepEqual(errors, []);
});
