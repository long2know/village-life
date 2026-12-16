import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { randomBytes } from "node:crypto";
import { mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { createServer } from "node:net";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { setTimeout as sleep } from "node:timers/promises";

const [bundlePath, hostPath, nginxFlag] = process.argv.slice(2);
if (!bundlePath || !hostPath || ![undefined, "--nginx", "--portal"].includes(nginxFlag)) {
  throw new Error("Usage: node tests/willowbank-browser.mjs APPBUNDLE SAVE_HOST_DLL [--nginx | --portal]");
}
const mount = nginxFlag === "--portal" ? "/village-life" : "";
const bundle = resolve(bundlePath), host = resolve(hostPath);
const temp = await mkdtemp(join(tmpdir(), "willowbank-browser-"));
const slot = "willowbank.checkpoint.v1";
const processes = [];
const runtimeErrors = [];
let socket;

function launch(program, args, options = {}) {
  const child = spawn(program, args, { ...options, stdio: ["ignore", "pipe", "pipe"] });
  const service = { child, messages: "", exited: false, done: null };
  service.done = new Promise(resolveExit => {
    child.on("error", error => { service.messages += error.message; });
    child.on("close", () => { service.exited = true; resolveExit(); });
  });
  for (const stream of [child.stdout, child.stderr]) stream.on("data", data => { service.messages += String(data); });
  processes.push(service);
  return service;
}

async function stop(service) {
  if (!service.exited) {
    service.child.kill();
    await Promise.race([service.done, sleep(3500, undefined, { ref: false })]);
    if (!service.exited) service.child.kill("SIGKILL");
  }
  await service.done;
}

async function until(read, reason, timeout = 15_000) {
  const end = Date.now() + timeout;
  while (Date.now() < end) {
    const value = await read();
    if (value) return value;
    await sleep(75);
  }
  throw new Error(reason);
}

async function startHost(port = 0) {
  const service = launch("dotnet", [host, "--urls", `http://127.0.0.1:${port}`], {
    env: { ...process.env, VILLAGELIFE_BUNDLE: bundle, VILLAGELIFE_SAVE_DIRECTORY: join(temp, "saves") },
  });
  const origin = await until(() => {
    if (service.exited) throw new Error(service.messages);
    return /Now listening on:\s+(http:\/\/127\.0\.0\.1:\d+)/.exec(service.messages)?.[1];
  }, "Save host did not listen");
  return { service, origin };
}

async function startProxy(origin) {
  const listeners = Array.from({ length: mount ? 2 : 1 }, () => createServer());
  await Promise.all(listeners.map(listener => new Promise((ok, fail) => listener.listen(0, "127.0.0.1", ok).once("error", fail))));
  const [port, portalPort] = listeners.map(listener => listener.address().port);
  await Promise.all(listeners.map(listener => new Promise((ok, fail) => listener.close(error => error ? fail(error) : ok()))));
  const file = join(temp, "nginx.conf");
  const site = (await readFile(new URL("../docker/play/default.conf", import.meta.url), "utf8"))
    .replace("listen 8080;", `listen 127.0.0.1:${port};`).replace("/srv/willowbank", `"${bundle}"`)
    .replaceAll("http://saves:8080", origin);
  const portal = mount ? `server {
    listen 127.0.0.1:${portalPort};
    location = ${mount} { return 308 ${mount}/; }
    location ${mount}/ { proxy_pass http://127.0.0.1:${port}/; }
    location / { return 404; }
  }` : "";
  await writeFile(file, `pid nginx.pid; error_log stderr; events {} http { access_log off; include /etc/nginx/mime.types;\n${site}\n${portal}\n}`);
  const proxy = launch("nginx", ["-p", `${temp}/`, "-c", file, "-g", "daemon off;"]);
  const base = `http://127.0.0.1:${portalPort ?? port}${mount}`;
  await until(async () => {
    if (proxy.exited) throw new Error(proxy.messages);
    try { return (await fetch(`${base}/api/health`)).ok; }
    catch (error) { if (!(error instanceof TypeError)) throw error; }
  }, "NGINX could not proxy to the save host");
  return base;
}

async function attachChrome(origin) {
  const profile = join(temp, "chrome");
  const chrome = launch(process.env.CHROME ?? "google-chrome", [
    "--headless", "--disable-background-networking", "--no-first-run", "--no-default-browser-check",
    "--disable-breakpad", "--use-angle=swiftshader", "--enable-unsafe-swiftshader",
    "--window-size=1280,950", "--remote-debugging-port=0", `--user-data-dir=${profile}`, "about:blank",
  ]);
  const port = await until(async () => {
    if (chrome.exited) throw new Error(chrome.messages);
    try { return (await readFile(join(profile, "DevToolsActivePort"), "utf8")).split("\n")[0]; }
    catch (error) { if (error.code !== "ENOENT") throw error; }
  }, "Chrome did not open a DevTools port");
  const tabs = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
  socket = new WebSocket(tabs.find(tab => tab.type === "page").webSocketDebuggerUrl);
  await new Promise((ok, fail) => {
    socket.addEventListener("open", ok, { once: true });
    socket.addEventListener("error", fail, { once: true });
  });

  let sequence = 0;
  const pending = new Map();
  const loadErrors = [];
  socket.addEventListener("message", event => {
    const reply = JSON.parse(event.data);
    if (reply.method === "Runtime.exceptionThrown") runtimeErrors.push(reply.params.exceptionDetails.text);
    if (reply.method === "Network.responseReceived" && reply.params.response.status >= 400) {
      const { status, url } = reply.params.response;
      loadErrors.push(`${status} ${new URL(url).pathname}`);
    }
    if (!reply.id) return;
    const { ok, fail } = pending.get(reply.id);
    pending.delete(reply.id);
    if (reply.error) fail(new Error(reply.error.message));
    else ok(reply.result);
  });
  function call(method, params = {}) {
    return new Promise((ok, fail) => {
      const id = ++sequence;
      pending.set(id, { ok, fail });
      socket.send(JSON.stringify({ id, method, params }));
    });
  }
  async function evaluate(expression) {
    const reply = await call("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true });
    if (reply.exceptionDetails) throw new Error(reply.exceptionDetails.exception?.description ?? reply.exceptionDetails.text);
    return reply.result.value;
  }
  async function click(selector) {
    const [x, y] = await evaluate(`(() => {
      const button = document.querySelector(${JSON.stringify(selector)});
      button.scrollIntoView({ block: "nearest" });
      const bounds = button.getBoundingClientRect();
      return [bounds.x + bounds.width / 2, bounds.y + bounds.height / 2];
    })()`);
    for (const type of ["mousePressed", "mouseReleased"]) {
      await call("Input.dispatchMouseEvent", { type, x, y, button: "left", clickCount: 1 });
    }
  }
  await call("Runtime.enable");
  await call("Page.enable");
  await call("Network.enable");
  await call("Page.navigate", { url: `${origin}/` });
  return { call, evaluate, click, loadErrors };
}

try {
  const backend = await startHost();
  const origin = nginxFlag ? await startProxy(backend.origin) : backend.origin;
  assert.equal((await (await fetch(`${origin}/api/health`)).json()).service, "willowbank-saves");
  assert.equal((await fetch(`${origin}/api/save`)).status, 401);
  if (mount) {
    assert.equal((await fetch(origin, { redirect: "manual" })).status, 308);
    assert.equal((await fetch(new URL("/api/health", origin))).status, 404);
    assert.equal((await fetch(new URL("/_framework/dotnet.native.wasm", origin))).status, 404);
  }
  const wasm = await fetch(`${origin}/_framework/dotnet.native.wasm`);
  assert.equal(wasm.headers.get("content-type"), "application/wasm");
  assert.deepEqual(new Uint8Array(await wasm.arrayBuffer()).slice(0, 8), Uint8Array.of(0, 97, 115, 109, 1, 0, 0, 0));

  const { call, evaluate, click, loadErrors } = await attachChrome(origin);
  const q = selector => `document.querySelector(${JSON.stringify(selector)})`;
  const text = selector => evaluate(`${q(selector)}?.textContent`);
  async function ready() {
    try {
      await until(async () => {
        const boot = await text("#boot");
        assert(!boot?.startsWith("Willowbank could not open"), boot);
        return evaluate(`${q("#play")}?.hidden === false`);
      }, "Published WASM app did not render");
    } catch (error) {
      error.message += `; page: ${await evaluate("location.href")}; boot: ${await text("#boot")}; HTTP errors: ${loadErrors.join(", ")}`;
      throw error;
    }
  }
  async function reload() {
    const before = await evaluate("performance.timeOrigin");
    await call("Page.reload");
    await until(async () => {
      try { return (await evaluate("performance.timeOrigin")) !== before; }
      catch (error) { if (!error.message.includes("context")) throw error; }
    }, "The page did not navigate on reload");
    await ready();
  }
  await ready();
  assert.equal(await evaluate(`${q("#hub")}.hidden`), !mount);
  if (mount) assert.equal(await evaluate(`${q("#hub")}.getAttribute("href")`), "/");
  const pixels = await evaluate(`new Promise(ok => requestAnimationFrame(() => {
    const canvas = document.querySelector("#world");
    const gl = canvas.getContext("webgl2");
    const colors = [];
    for (const [x, y] of [[.15, .47], [.5, .5], [.64, .29], [.8, .66], [.9, .92]]) {
      const pixel = new Uint8Array(4);
      gl.readPixels(Math.floor(canvas.width * x), Math.floor(canvas.height * y), 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, pixel);
      colors.push(pixel.join());
    }
    ok(colors);
  }))`);
  assert(new Set(pixels).size > 2, `The WebGL scene did not paint distinct terrain pixels: ${pixels}`);
  const choose = site => click(`#sites [data-site="${site}"]`);
  const action = async title => {
    await until(() => evaluate(`${q("#work-action")}.textContent === ${JSON.stringify(title)} && !${q("#work-action")}.disabled`),
      `Action did not become available: ${title}`);
    await click("#work-action");
  };
  const worker = name => evaluate(`(() => {
    const input = document.querySelector("#worker");
    input.value = ${JSON.stringify(name)};
    input.dispatchEvent(new Event("change", { bubbles: true }));
  })()`);
  const job = async (site, name, title) => {
    await choose(site);
    await worker(name);
    await action(title);
    await action("Collect");
  };
  const cached = () => evaluate(`JSON.parse(localStorage.getItem(${JSON.stringify(slot)}))`);

  await choose("fish");
  assert.match(await text("#work-detail"), /Repair the bridge/);
  await click('#map-labels [data-site="pine"]');
  await worker("bram");
  await action("Gather timber");
  const active = JSON.parse((await cached()).save).work[0];
  assert.equal(active.job, "chop");
  assert.equal(active.end - active.start, 5250);
  assert.equal(await text("#wood"), "0/12");
  if (process.env.WILLOWBANK_TEST_SCREENSHOT) {
    await sleep(1400);
    const frame = await call("Page.captureScreenshot", { format: "png" });
    await writeFile(process.env.WILLOWBANK_TEST_SCREENSHOT, Buffer.from(frame.data, "base64"), { flag: "wx" });
  }
  await reload();
  assert.deepEqual(JSON.parse((await cached()).save).work[0], active);
  await action("Collect");
  assert.equal(await text("#wood"), "4/12");
  assert(await evaluate(`${q("#cancel-work")}.hidden`));

  await choose("home");
  await worker("bram");
  await action("Raise a cottage");
  assert.equal(await text("#wood"), "0/12");
  assert(await evaluate(`!${q("#cancel-work")}.hidden`));
  await click("#cancel-work");
  assert.match(await text("#notice"), /supplies were returned/);
  assert.equal(await text("#wood"), "4/12");
  assert.equal(JSON.parse((await cached()).save).work.length, 0);
  await job("home", "bram", "Raise a cottage");
  assert.equal(await text("#wood"), "0/24");
  await job("pine", "bram", "Gather timber");
  await job("pine", "bram", "Gather timber");
  await job("bridge", "bram", "Repair the bridge");
  assert.equal(await text("#banks"), "Both banks open");
  await job("fish", "bram", "Catch fish");
  await job("spring", "bram", "Fill jugs");
  await job("garden", "iona", "Plant the garden");
  await job("family", "iona", "Welcome a child");
  assert.equal(await text("#chapter"), "Chapter complete");
  await click('[data-resident="fern"]');
  await evaluate('document.querySelector("#resident-name").select()');
  await call("Input.insertText", { text: "Ash" });
  await click('#rename [type="submit"]');
  assert.equal(await text('[data-resident="fern"] b'), "Ash");

  await until(async () => (await text("#save-status")) === "Saved here and on server", "Server did not acknowledge the chapter");
  const record = await cached();
  const saved = JSON.parse(record.save);
  const headers = { Authorization: `Bearer ${record.key}` };
  const serverRecord = await fetch(`${origin}/api/save`, { headers });
  assert.equal(serverRecord.headers.get("etag"), `"${saved.revision}"`);
  assert.deepEqual(await serverRecord.json(), saved);
  assert.equal((await fetch(`${origin}/api/save`, { headers: { Authorization: `Bearer ${randomBytes(32).toString("hex")}` } })).status, 404);
  const stale = { ...saved, revision: saved.revision + 1, morale: 0 };
  assert.equal((await fetch(`${origin}/api/save`, {
    method: "PUT", body: JSON.stringify(stale), headers: { ...headers, "Content-Type": "application/json", "If-Match": '"0"' },
  })).status, 409, "A stale writer must not overwrite even with a larger submitted revision");
  assert.equal((await fetch(`${origin}/api/save`, {
    method: "PUT", body: JSON.stringify({ ...stale, home: false }),
    headers: { ...headers, "Content-Type": "application/json", "If-Match": `"${saved.revision}"` },
  })).status, 400, "A structurally inconsistent checkpoint must be rejected");

  await stop(backend.service);
  const restarted = await startHost(new URL(backend.origin).port);
  // Keep the browser's slot key but remove its local copy to require a server restore.
  await evaluate(`(() => {
    const key = ${JSON.stringify(slot)};
    const record = JSON.parse(localStorage.getItem(key));
    localStorage.setItem(key, JSON.stringify({ key: record.key, save: null }));
  })()`);
  await reload();
  assert.equal(await text('[data-resident="fern"] b'), "Ash");
  assert.equal(await text("#chapter"), "Chapter complete");
  assert.equal(await text("#banks"), "Both banks open");
  await call("Emulation.setDeviceMetricsOverride", { width: 390, height: 844, deviceScaleFactor: 1, mobile: true });
  assert(await evaluate("document.documentElement.scrollWidth <= window.innerWidth"), "Phone layout has horizontal overflow");
  if (nginxFlag) {
    await stop(restarted.service);
    await reload();
    await until(async () => (await text("#save-status")) === "Saved on this browser only", "Offline fallback was not reported");
    assert.equal(await text('[data-resident="fern"] b'), "Ash", "Local checkpoint did not reopen with the save service offline");
  }
  assert.deepEqual(runtimeErrors, []);
  const extra = `${nginxFlag ? ", offline browser saves" : ""}${mount ? `, and the ${mount}/ portal mount` : ""}`;
  console.log(`PASS: real WASM/WebGL, cancellation, reload, full chapter, guarded writes, server restart restore${extra}`);
} finally {
  socket?.close();
  for (const process of processes.reverse()) await stop(process);
  await rm(temp, { recursive: true, force: true });
}
