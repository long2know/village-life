const storageKey = "willowbank.checkpoint.v1";
const endpoint = new URL("./api/save", import.meta.url);
const validKey = /^[0-9a-f]{64}$/;

function newKey() {
  const bytes = crypto.getRandomValues(new Uint8Array(32));
  return Array.from(bytes, byte => byte.toString(16).padStart(2, "0")).join("");
}

function request(key, method, body, serverRevision = null) {
  const headers = { Authorization: `Bearer ${key}` };
  if (body !== undefined) {
    headers["Content-Type"] = "application/json";
    if (serverRevision === null) headers["If-None-Match"] = "*";
    else headers["If-Match"] = `"${serverRevision}"`;
  }
  return fetch(endpoint, { method, body, headers, credentials: "omit", cache: "no-store",
    signal: AbortSignal.timeout(2500) });
}

export async function openCheckpoints(api, status) {
  let record = null;
  try {
    const stored = localStorage.getItem(storageKey);
    if (stored !== null) {
      record = JSON.parse(stored);
      if (!record || !validKey.test(record.key) || (typeof record.save !== "string" && record.save !== null))
        throw new Error("This browser's checkpoint record is invalid. It has not been overwritten.");
    }
  } catch (error) {
    if (!(error instanceof DOMException)) throw error;
  }
  const key = record?.key ?? newKey();
  let remote = null;
  let serverRevision = record?.serverRevision ?? null;
  try {
    const response = await request(key, "GET");
    if (response.ok) remote = await response.text();
    else if (response.status === 404) serverRevision = null;
    else status("Save service unavailable");
  } catch {
    status("Save service unavailable");
  }

  const local = record?.save ?? null;
  const revision = text => text === null ? -1 : JSON.parse(text).revision;
  let latest = local;
  if (remote !== null && (local === null || remote === local ||
      (serverRevision === revision(local) && revision(remote) > revision(local)))) {
    latest = remote;
    serverRevision = revision(remote);
  }
  if (latest === null) api.NewGame(Date.now());
  else api.Restore(latest);

  let pending = null;
  let writing = false;
  function persist() {
    try {
      localStorage.setItem(storageKey, JSON.stringify({ key, save: latest, serverRevision }));
      return true;
    } catch (error) {
      if (!(error instanceof DOMException)) throw error;
      return false;
    }
  }

  async function flush() {
    if (writing) return;
    writing = true;
    try {
      while (pending) {
        const next = pending;
        pending = null;
        try {
          const response = await request(key, "PUT", next.save, serverRevision);
          if (response.ok) {
            serverRevision = revision(next.save);
            status(persist() ? "Saved here and on server" : "Browser storage is blocked; this save cannot reopen here");
          } else if (response.status === 409)
            status(next.local ? "Saved here; server checkpoint conflicts" : "Server checkpoint conflicts; this change is not saved");
          else status(next.local ? "Saved on this browser only" : "Could not save this change");
        } catch {
          status(next.local ? "Saved on this browser only" : "Could not save this change");
        }
      }
    } finally {
      writing = false;
    }
  }

  function save() {
    latest = api.Save();
    const persisted = persist();
    status(persisted ? "Saved here; syncing" : "Saving to server...");
    pending = { save: latest, local: persisted };
    void flush();
  }

  save();
  return { save };
}
