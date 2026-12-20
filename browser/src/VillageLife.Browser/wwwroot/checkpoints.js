const storageKey = "willowbank.checkpoint.v1";
const endpoint = new URL("./api/save", import.meta.url);
const validKey = /^[0-9a-f]{64}$/;
const gameKey = `willowbank.player:${new URL(".", import.meta.url).pathname}`;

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

export async function openSession(api, status) {
  let health;
  try {
    health = await fetch(new URL("./api/health", import.meta.url), {
      cache: "no-store", signal: AbortSignal.timeout(5000),
    });
  } catch (error) {
    if (!(error instanceof TypeError || error.name === "TimeoutError")) throw error;
  }
  if (health?.ok) {
    const { service } = await health.json();
    if (service === "village-life-managed") return openManaged(api, status);
    if (service !== "willowbank-saves") throw new Error("Unknown game service.");
  } else {
    // Only an existing classic checkpoint may open without a server. Never replace a managed save.
    const unavailable = health ? `Game service unavailable (HTTP ${health.status}).` : "Game service unreachable.";
    if (localStorage.getItem(gameKey) || !localStorage.getItem(storageKey)) throw new Error(unavailable);
    status(unavailable);
  }
  const checkpoint = await openCheckpoints(api, status);
  return {
    now: Date.now,
    perform(verb, site, resident, value) {
      const turn = JSON.parse(api.Perform(verb, site, resident, value, Date.now()));
      if (turn.changed) checkpoint.save();
      return turn;
    },
  };
}

function playerKey() {
  let key = localStorage.getItem(gameKey);
  if (key === null) {
    key = newKey();
    localStorage.setItem(gameKey, key);
  }
  if (!validKey.test(key)) throw new Error("Invalid player slot. Your village has not been overwritten.");
  return key;
}

async function openManaged(api, status) {
  // First visits from concurrent tabs should create a single server slot.
  const key = navigator.locks ? await navigator.locks.request(gameKey, playerKey) : playerKey();
  let serverNow, receivedAt;
  async function send(action, command) {
    const headers = { Authorization: `Bearer ${key}` };
    if (command) headers["Content-Type"] = "application/json";
    const response = await fetch(new URL(`./api/game/${action}`, import.meta.url), {
      method: "POST", headers, body: JSON.stringify(command), credentials: "omit",
      redirect: "error", cache: "no-store", signal: AbortSignal.timeout(10_000),
    });
    if (!response.ok && !(command && (response.status === 409 || response.status === 422)))
      throw new Error(`Game service returned HTTP ${response.status}.`);
    const { save, now, message } = await response.json();
    if (typeof save !== "string" || !Number.isSafeInteger(now))
      throw new Error("Invalid checkpoint response from the game service.");
    api.Restore(save);
    serverNow = now;
    receivedAt = performance.now();
    status("Saved on server");
    return { changed: response.ok, message };
  }
  await send("open");
  return {
    now: () => serverNow + (performance.now() - receivedAt),
    perform(verb, site, resident, value, revision) {
      status("Saving turn...");
      return send("turn", { verb, site, resident, value, revision });
    },
  };
}

async function openCheckpoints(api, status) {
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
