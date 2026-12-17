import { sustainTaps } from "./taps.js";
import { gameSource, launchGame, provision, takeInstallLink } from "./provision.js";

async function wm(...args) {
  const result = await globalThis.vm.exec("wm", args, { signal: AbortSignal.timeout(15_000) });
  if (result.exitCode !== 0) throw new Error(`Android rejected wm ${args.join(" ")}`);
  return result.stdout;
}

function addPanelToggle(stage) {
  const button = document.createElement("button");
  button.id = "landscape-toggle";
  button.type = "button";
  button.className = "btn btn-sm";
  button.setAttribute("aria-controls", "android-column");
  function setExpanded(expanded) {
    button.setAttribute("aria-expanded", String(expanded));
    button.title = expanded ? "Hide controls" : "Show controls";
    button.setAttribute("aria-label", button.title);
    button.textContent = expanded ? "\u203a" : "\u2039";
  }
  setExpanded(true);
  button.addEventListener("click", () => setExpanded(button.getAttribute("aria-expanded") !== "true"));
  stage.after(button);
}

async function startPhone(link) {
  const stage = document.querySelector("#left");
  const screen = document.querySelector("#fb");
  const status = document.createElement("output");
  status.id = "landscape-status";
  status.textContent = "Checking the installed game...";
  stage.append(status);
  try {
    const source = link ?? await gameSource(globalThis.vm);
    if (!source && new URLSearchParams(location.search).get("landscape") !== "1") {
      stage.dataset.startup = "idle";
      status.remove();
      return;
    }

    status.textContent = "Switching Android to landscape...";
    const width = screen.width;
    const height = Math.round(width * width / screen.height);
    const size = `${width}x${height}`;

    // Keep a landscape window from the first activity. Rotating during
    // startup can repeatedly destroy the APK's compatibility activity.
    await wm("user-rotation", "lock", "0");
    await wm("fixed-to-user-rotation", "enabled");
    await wm("set-ignore-orientation-request", "true");
    await wm("density", String(Math.round(width * 160 / 720)));
    await wm("size", size);
    if (!(await wm("size")).includes(`Override size: ${size}`)) {
      throw new Error("Android did not apply the landscape size");
    }
    stage.style.setProperty("--landscape-height", height);
    sustainTaps(screen);
    stage.dataset.landscape = "ready";
    addPanelToggle(stage);
    let startup = "idle";
    if (source && !globalThis.android.apk.length) {
      if (source.installed) {
        status.textContent = "Opening Village Life...";
        await launchGame(globalThis.vm);
        startup = "launched";
      } else {
        status.textContent = "Loading the APK from this host...";
        if (await provision(source, globalThis.android, document.querySelector("#apkfile"))) startup = "installing";
      }
    }
    stage.dataset.startup = startup;
    status.remove();
  } catch (error) {
    stage.dataset.startup = "failed";
    if (!stage.dataset.landscape) stage.dataset.landscape = "failed";
    status.setAttribute("role", "alert");
    status.textContent = `Game startup failed: ${error.message} Retry or use Install APK.`;
  }
}

const link = takeInstallLink();
const timer = setInterval(() => {
  const phone = globalThis.android;
  if (phone?.marks?.touchable == null || !globalThis.vm) return;
  if (phone.marks.screen_checked == null && !phone.state["boot completed"]) return;
  clearInterval(timer);
  startPhone(link);
}, 250);
