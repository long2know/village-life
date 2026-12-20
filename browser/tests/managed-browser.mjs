import assert from "node:assert/strict";
import { randomBytes } from "node:crypto";
import { until, withChrome } from "./chrome.mjs";

const url = process.argv[2];
if (!/^http:\/\/(?:127\.0\.0\.1|localhost):\d+\/(?:[\w-][\w.-]*\/)*$/.test(url))
  throw new Error("Usage: node tests/managed-browser.mjs http://127.0.0.1:8917/village-life/ (disposable host only)");
const base = new URL(url);
const prefix = base.pathname;
if (prefix !== "/") {
  const redirect = await fetch(url.slice(0, -1) + "?visit=1", { redirect: "manual" });
  assert.equal(redirect.status, 308);
  assert.equal(redirect.headers.get("location"), `${prefix}?visit=1`);
  for (const path of ["/", "/api/health", "/_framework/dotnet.js", prefix.slice(0, -1) + "-other/"])
    assert.equal((await fetch(new URL(path, base))).status, 404, path);
}
assert.equal((await (await fetch(new URL("api/health", base))).json()).service, "village-life-managed");
assert.equal((await fetch(new URL("api/game/open", base), { method: "POST" })).status, 401);

function slot() {
  const headers = { Authorization: `Bearer ${randomBytes(32).toString("hex")}`, "Content-Type": "application/json" };
  const post = (path, body) => fetch(new URL(`api/game/${path}`, base), {
    method: "POST", headers, redirect: "error", body: JSON.stringify(body),
  });
  return {
    async read() {
      const response = await post("open");
      assert.equal(response.status, 200);
      return JSON.parse((await response.json()).save);
    },
    turn: command => post("turn", { revision: 0, site: "", resident: "", value: "", ...command }),
  };
}

const one = slot(), other = slot();
const fresh = await one.read();
assert.equal(fresh.revision, 0);
assert.equal(fresh.opening.stage, "Founders");
assert.equal((await one.turn({ verb: "continue" })).status, 422);
assert.equal((await one.turn({ verb: "name", resident: "iona", value: "Ada", now: 0 })).status, 400);
assert.deepEqual(await one.read(), fresh);
const name = { verb: "name", resident: "iona", value: "Ada" };
const replies = await Promise.all([one.turn(name), one.turn(name)]);
assert.deepEqual(replies.map(r => r.status).sort(), [200, 409]);
const updated = await one.read();
assert.equal(updated.revision, 1);
assert.equal(updated.residents[0].name, "Ada");
assert.equal((await other.read()).revision, 0);
assert.deepEqual(JSON.parse((await replies.find(r => r.status === 409).json()).save), updated);

await withChrome(async ({ call, run, errors, paths }) => {
  const wait = (expression, reason) => until(() => run(expression), reason);
  async function visit() {
    await call("Page.navigate", { url: "about:blank" });
    await wait(`location.href === "about:blank"`, "Could not leave the village.");
    await call("Page.navigate", { url });
    await until(async () => {
      const message = await run(`document.querySelector("#boot")?.textContent`);
      if (message?.includes("could not open")) throw new Error(message);
      return run(`document.querySelector("#play")?.hidden === false`);
    }, "The game did not finish loading.");
  }
  async function click(selector, touch = false) {
    const point = await run(`(() => {
      const button = document.querySelector(${JSON.stringify(selector)});
      if (!button?.checkVisibility() || button.disabled) return null;
      button.scrollIntoView({block: "center"});
      const r = button.getBoundingClientRect(), x = r.x + r.width / 2, y = r.y + r.height / 2;
      return button.contains(document.elementFromPoint(x, y)) ? { x, y } : null;
    })()`);
    assert(point, `Control not reachable: ${selector}`);
    if (touch) {
      await call("Emulation.setTouchEmulationEnabled", { enabled: true });
      await call("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: [point] });
      await call("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
      await call("Emulation.setTouchEmulationEnabled", { enabled: false });
      return;
    }
    for (const type of ["mousePressed", "mouseReleased"])
      await call("Input.dispatchMouseEvent", { type, ...point, button: "left", clickCount: 1 });
  }
  const text = (selector, expected) => wait(
    `document.querySelector(${JSON.stringify(selector)})?.textContent === ${JSON.stringify(expected)}`,
    `Expected ${selector} to read "${expected}".`);

  await call("Page.addScriptToEvaluateOnNewDocument", { source: `
    const play = OscillatorNode.prototype.start;
    window.playedNotes = 0;
    OscillatorNode.prototype.start = function (...args) { window.playedNotes++; return play.apply(this, args); };
  ` });
  await visit();
  await text("#goal", "Meet the founders");
  assert(paths.includes(`${prefix}_framework/VillageLife.Core.wasm`));
  assert(paths.includes(`${prefix}_framework/VillageLife.Browser.wasm`));
  const colors = await run(`new Promise(done => requestAnimationFrame(() => {
    const gl = document.getElementById("world").getContext("webgl2");
    const pixels = new Set();
    for (let i = 1; i < 10; i++) {
      const pixel = new Uint8Array(4);
      gl.readPixels(gl.drawingBufferWidth * i / 10, gl.drawingBufferHeight / 2, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, pixel);
      pixels.add(pixel.join());
    }
    done(pixels.size);
  }))`);
  assert(colors > 2, "The WebGL map must render varied terrain.");
  assert.equal(await run("window.playedNotes"), 0);
  await click("#sound");
  await text("#sound", "Sound on");
  const initialNotes = await run("window.playedNotes");
  await run(`document.querySelector("#founder-name").select()`);
  await call("Input.insertText", { text: "Rowan" });
  await click("#founders button");
  await text("#founder-label", "Founder 2 of 2");
  await wait("window.playedNotes > " + initialNotes, "The successful turn did not play a sound.");
  await click("#founders button");
  await text("#goal", "Shelter");
  await click('#map-labels [data-site="home"]');
  await click("#work-action");
  await text("#household-detail", "2 named / 1 settled");
  await visit();
  await text('[data-resident="iona"] b', "Rowan");
  await text("#household-detail", "2 named / 1 settled");
  await click("#work-action");
  await text("#goal", "Shelter complete");
  await click("#guide-action");
  await text("#goal", "Gather Water");
  await click('#map-labels [data-site="spring"]', true);
  await text("#work-action", "Fill jugs");
  await click("#work-action");
  await text("#work-action", "Working...");
  await click("#cancel-work");
  await text("#work-action", "Fill jugs");
  await click("#work-action");
  await text("#work-action", "Working...");
  await visit();
  await text("#work-action", "Collect");
  await text("#water", "0/24");
  await click("#work-action");
  await text("#goal", "Water collected");
  await text("#water", "5/24");
  await visit();
  await text("#goal", "Water collected");
  await click("#guide-action");
  await text("#goal", "Open the far bank");
  await call("Emulation.setDeviceMetricsOverride", { width: 390, height: 844, deviceScaleFactor: 1, mobile: true });
  assert(await run("document.documentElement.scrollWidth <= innerWidth"), "Horizontal overflow on mobile.");
  assert(!paths.some(p => /[.](apk|obb|erofs)$|_android|wasmdroid/i.test(p)), "Unexpected guest asset request.");
  assert.deepEqual(paths.filter(p => p.startsWith("/") && !p.startsWith(prefix) && p !== "/favicon.ico"), []);
  assert.deepEqual(errors, []);
  console.log("PASS: .NET WASM, WebGL2, Web Audio, player isolation, revision conflicts, opening and server resume");
}, ["--use-angle=swiftshader", "--enable-unsafe-swiftshader"]);
