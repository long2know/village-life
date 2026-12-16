import { spawn } from "node:child_process";
import { mkdtemp, readFile, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { setTimeout as sleep } from "node:timers/promises";

export async function until(query, label, timeout = 15_000) {
  const end = Date.now() + timeout;
  while (Date.now() < end) {
    if (await query()) return;
    await sleep(80);
  }
  throw new Error(label);
}

export async function withChrome(scenario, flags = []) {
  const profile = await mkdtemp(join(tmpdir(), "village-chrome-"));
  const chrome = spawn(process.env.CHROME ?? "google-chrome", [
    "--headless", "--no-first-run", "--no-default-browser-check", "--disable-background-networking",
    "--disable-breakpad", "--window-size=1280,950", "--remote-debugging-port=0",
    ...flags, `--user-data-dir=${profile}`, "about:blank",
  ], { stdio: "ignore" });
  let socket, exited = false, launchError;
  const closed = new Promise(resolve => chrome.once("close", () => { exited = true; resolve(); }));
  chrome.once("error", error => { launchError = error; });
  try {
    let port;
    await until(async () => {
      if (launchError) throw launchError;
      if (exited) throw new Error("Chrome closed before starting.");
      try { [port] = (await readFile(join(profile, "DevToolsActivePort"), "utf8")).split("\n"); }
      catch (error) { if (error.code !== "ENOENT") throw error; }
      return !!port;
    }, "Chrome DevTools did not start.");
    const tabs = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
    socket = new WebSocket(tabs.find(tab => tab.type === "page").webSocketDebuggerUrl);
    await new Promise((ok, fail) => {
      socket.addEventListener("open", ok, { once: true });
      socket.addEventListener("error", fail, { once: true });
    });
    const requests = new Map(), errors = [], paths = [];
    let sequence = 0;
    socket.addEventListener("message", event => {
      const reply = JSON.parse(event.data), task = requests.get(reply.id);
      if (reply.method === "Runtime.exceptionThrown") errors.push(reply.params.exceptionDetails.text);
      if (reply.method === "Network.requestWillBeSent") paths.push(new URL(reply.params.request.url).pathname);
      if (!task) return;
      requests.delete(reply.id);
      clearTimeout(task.timer);
      if (reply.error) task.reject(new Error(reply.error.message));
      else task.resolve(reply.result);
    });
    socket.addEventListener("close", () => {
      for (const task of requests.values()) {
        clearTimeout(task.timer);
        task.reject(new Error("Chrome disconnected."));
      }
      requests.clear();
    });
    function call(method, params = {}) {
      return new Promise((resolve, reject) => {
        if (socket.readyState !== WebSocket.OPEN) throw new Error("Chrome is no longer connected.");
        const id = ++sequence;
        const timer = setTimeout(() => {
          requests.delete(id);
          reject(new Error(`Chrome did not answer ${method}.`));
        }, 30_000);
        requests.set(id, { resolve, reject, timer });
        socket.send(JSON.stringify({ id, method, params }));
      });
    }
    async function run(expression) {
      const reply = await call("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true });
      if (reply.exceptionDetails) throw new Error(reply.exceptionDetails.text);
      return reply.result.value;
    }
    await call("Page.enable");
    await call("Runtime.enable");
    await call("Network.enable");
    await scenario({ call, run, errors, paths });
  } finally {
    socket?.close();
    if (!exited) {
      chrome.kill();
      await Promise.race([closed, sleep(3500, undefined, { ref: false })]);
      if (!exited) chrome.kill("SIGKILL");
    }
    await closed;
    await rm(profile, { recursive: true, force: true, maxRetries: 6, retryDelay: 100 });
  }
}
