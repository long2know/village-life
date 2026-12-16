// Only a private link issued by the operator can request an installation.
export function takeInstallLink() {
  const fields = new URLSearchParams(location.hash.slice(1));
  if (!fields.has("install")) return null;
  history.replaceState(history.state, "", location.pathname + location.search);
  return { key: fields.get("install"), integrity: fields.get("integrity") };
}

export async function provision(link, phone, input) {
  if (!/^[\w-]{43}$/.test(link.key) || !/^sha256-[A-Za-z0-9+/]{43}=$/.test(link.integrity)) {
    throw new Error("Invalid private install link. Get the current link from the host.");
  }
  if (phone.facts.continue?.outcome === "continued" &&
      !confirm("Install the host's APK on this saved phone? Cancel to keep the installed version.")) return;
  if (!input || phone.apk.length) throw new Error("The phone installer is not available or is already in use.");

  const response = await fetch("/local-install.apk", {
    mode: "same-origin", credentials: "omit", cache: "no-store", redirect: "error",
    headers: { Authorization: `Bearer ${link.key}` }, integrity: link.integrity,
    signal: AbortSignal.timeout(300_000),
  });
  if (!response.ok) throw new Error("APK unavailable. Get the current private install link from the host.");
  const apk = await response.blob();
  if (phone.apk.length) throw new Error("Another installation started. No private update was applied.");

  // Reuse Wasmdroid's streamed Android package install and its normal progress/error UI.
  const files = new DataTransfer();
  files.items.add(new File([apk], "game.apk", { type: apk.type }));
  input.files = files.files;
  input.dispatchEvent(new Event("change"));
  if (!phone.apk.length) throw new Error("Wasmdroid did not accept the APK.");
}
