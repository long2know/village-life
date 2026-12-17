const GAME = "com.playdemic.villagelife.android";

export function takeInstallLink() {
  const fields = new URLSearchParams(location.hash.slice(1));
  if (!fields.has("install")) return null;
  history.replaceState(history.state, "", location.pathname + location.search);
  return { key: fields.get("install"), integrity: fields.get("integrity") };
}

async function command(vm, ...args) {
  const result = await vm.exec("cmd", args, { signal: AbortSignal.timeout(60_000) });
  if (result.exitCode !== 0) throw new Error(`Android rejected ${args[0]} ${args[1]}.`);
  return result.stdout;
}

export async function gameSource(vm) {
  // Ask the actual phone, not localStorage: a new phone and a saved phone share an origin.
  const packages = await command(vm, "package", "list", "packages", GAME);
  if (packages.split(/\r?\n/).some(line => line.trim() === `package:${GAME}`)) {
    return { installed: true };
  }
  const reply = await fetch("./game.json", { mode: "same-origin", cache: "no-store", redirect: "error" });
  if (!reply.ok) throw new Error(`Cannot read the host's game settings (HTTP ${reply.status}).`);
  const { integrity } = await reply.json();
  return integrity === undefined ? null : { integrity };
}

export async function launchGame(vm) {
  const intent = ["-a", "android.intent.action.MAIN", "-c", "android.intent.category.LAUNCHER"];
  const resolved = await command(vm, "package", "resolve-activity", "--brief", ...intent, GAME);
  const component = resolved.trim().split("\n").at(-1).trim();
  if (!component.startsWith(`${GAME}/`) || !/^[\w.]+\/[\w.$]+$/.test(component)) {
    throw new Error("Village Life is installed but Android could not find its launcher.");
  }
  const output = await command(vm, "activity", "start-activity", "-W", ...intent, "-n", component);
  if (!/^Status: ok\s*$/m.test(output)) throw new Error("Android could not open Village Life.");
}

export async function provision(source, phone, input) {
  const privateLink = "key" in source;
  if ((privateLink && !/^[\w-]{43}$/.test(source.key)) || !/^sha256-[A-Za-z0-9+/]{43}=$/.test(source.integrity)) {
    throw new Error("Invalid package integrity or private link. Reload from the current host.");
  }
  if (privateLink && phone.facts.continue?.outcome === "continued" &&
      !confirm("Install the host's APK on this saved phone? Cancel to keep the installed version.")) return false;
  if (!input || phone.apk.length) throw new Error("The phone installer is not available or is already in use.");

  const response = await fetch(privateLink ? "./local-install.apk" : "./game.apk", {
    mode: "same-origin", credentials: privateLink ? "omit" : "same-origin", cache: "no-store", redirect: "error",
    headers: privateLink ? { Authorization: `Bearer ${source.key}` } : {}, integrity: source.integrity,
    signal: AbortSignal.timeout(300_000),
  });
  if (!response.ok) throw new Error(`APK unavailable (HTTP ${response.status}).`);
  const apk = await response.blob();
  if (phone.apk.length) throw new Error("Another installation started. No update was applied.");

  // Reuse Wasmdroid's streamed Android package install and its normal progress/error UI.
  const files = new DataTransfer();
  files.items.add(new File([apk], "game.apk", { type: apk.type }));
  input.files = files.files;
  input.dispatchEvent(new Event("change"));
  if (!phone.apk.length) throw new Error("Wasmdroid did not accept the APK.");
  return true;
}
