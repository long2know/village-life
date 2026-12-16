import { Terrain } from "./terrain.js";
import { WorkMenu } from "./workmenu.js";
import { CarePanel } from "./care.js";
import { Housing } from "./housing.js";
import { Relationships } from "./relationships.js";
import { Settlement } from "./settlement.js";
import { Inventory } from "./inventory.js";
import { Music } from "./music.js";

const $ = id => document.getElementById(id);
const tabSlot = `vl-private-tab:${new URL(".", import.meta.url).pathname}`;
let key = "", map, village, working = false, workMenu, carePanel, housing, relationships, settlement, inventory;
let previewInstance = null;
let client;
let resumeGeneration = 0;
const music = new Music($("audio"), $("music"), request, message);
const modes = {
  fresh: "Local Revival save",
  backup: "Working copy of a Revival SQLite save",
  legacy: "Working copy of a legacy private_state save",
};

async function request(path, data) {
  const request = { headers: { Authorization: `Bearer ${key}` }, cache: "no-store",
    credentials: "omit", signal: AbortSignal.timeout(15000) };
  if (data !== undefined) {
    request.method = "POST";
    request.headers["Content-Type"] = "application/json";
    request.body = JSON.stringify(data);
  }
  const response = await fetch(new URL(`./api/${path}`, import.meta.url), request);
  if (!response.ok) {
    const type = response.headers.get("content-type");
    const body = type?.startsWith("application/json") ? await response.json() : null;
    if (response.status === 401 && $("open").hidden) {
      tabTicket("");
      key = "";
      location.reload();
    }
    const error = new Error(body?.error || `Original browser request failed (${response.status}).`);
    error.status = response.status;
    throw error;
  }
  return response;
}

function message(text, error = false) {
  $("status").textContent = text;
  $("status").dataset.error = String(error);
}

async function loadFrame(pose) {
  const response = await request(`frame/${pose.id}`);
  return client.unpack(await response.arrayBuffer(), pose.w, pose.h);
}

function options(control, entities) {
  const previous = control.value;
  control.replaceChildren(...entities.map(entity => new Option(entity.name, entity.id)));
  if (entities.some(entity => entity.id === previous)) control.value = previous;
  control.disabled = entities.length === 0;
}

function item(text) {
  const li = document.createElement("li");
  li.textContent = text;
  return li;
}

function selection() {
  const person = village.entities.find(entity => entity.id === $("villager").value);
  const source = village.entities.find(entity => entity.id === $("source").value);
  const hasWork = source && village.work.some(job => job.source === source.id);
  $("source-info").textContent = !source ? "No gathering sites are listed here."
    : `${source.gatherSeconds} seconds base time${hasWork ? " · work in progress or ready" : ""}`;
  $("gather").disabled = working || !person?.canWork || !source || hasWork;
  $("rename").querySelector("button").disabled = working || !person;
  for (const marker of $("markers").children) {
    marker.setAttribute("aria-pressed", String(marker.dataset.id === person?.id || marker.dataset.id === source?.id));
  }
}

function markers() {
  const entries = village.entities.filter(entity => entity.kind === "villager_type" || entity.gatherSeconds);
  $("markers").replaceChildren(...entries.map(entity => {
    const button = document.createElement("button");
    const person = entity.kind === "villager_type";
    button.className = person ? "marker person" : "marker";
    button.type = "button";
    button.textContent = person ? "V" : "+";
    button.title = button.ariaLabel = entity.name;
    Object.assign(button.dataset, { id: entity.id, x: entity.x, y: entity.y });
    button.addEventListener("click", () => selectEntity(entity.id));
    return button;
  }));
}

function selectEntity(id) {
  const entity = village?.entities.find(obj => obj.id === id);
  if (!entity) return;
  if (entity.kind === "villager_type" || entity.gatherSeconds) {
    const select = $(entity.kind === "villager_type" ? "villager" : "source");
    select.value = id;
    select.dispatchEvent(new Event("change"));
  } else if (entity.kind === "shelter") {
    if (!housing?.select(id)) {
      message(`${entity.name}: no saved beds.`);
      return;
    }
  } else {
    workMenu?.selectSite(id);
  }
  message(entity.name);
}

$("viewport").addEventListener("original-select", event => selectEntity(event.detail));
$("show-sites").addEventListener("click", () => {
  $("markers").hidden = !$("markers").hidden;
  $("show-sites").setAttribute("aria-pressed", String(!$("markers").hidden));
});

function positionMarkers() {
  const frame = $("viewport");
  for (const marker of $("markers").children) {
    const [x, y] = map.markerPoints.get(marker.dataset.id) ?? map.project(Number(marker.dataset.x), Number(marker.dataset.y));
    marker.hidden = x < 0 || y < 0 || x > frame.clientWidth || y > frame.clientHeight;
    marker.style.left = `${x}px`;
    marker.style.top = `${y}px`;
  }
}

function renderWork() {
  for (const row of $("work").children) {
    const button = row.querySelector("button");
    if (!button) continue;
    const left = client.remaining(Number(row.dataset.ends));
    button.disabled = working || left > 0;
    button.textContent = left ? `${left}s` : "Collect";
  }
}

function refresh(next, received = performance.now()) {
  client.api.SyncClock(next.clock, received);
  village = next;
  $("village-name").textContent = next.name;
  $("village-details").textContent = `${next.region} · level ${next.level} · ${modes[next.mode]}`;
  music.refresh(next);
  options($("villager"), next.entities.filter(entity => entity.kind === "villager_type"));
  options($("source"), next.entities.filter(entity => entity.gatherSeconds));
  inventory ??= new Inventory(loadFrame, message);
  inventory.refresh(next);
  $("work").replaceChildren(...next.work.map(job => {
    const row = item(job.task);
    row.dataset.ends = job.ends;
    const button = document.createElement("button");
    button.type = "button";
    button.addEventListener("click", () => void action("harvest", { job: job.id }, "Original work collected."));
    row.append(button);
    return row;
  }));
  if (next.work.length === 0) $("work").append(item("No active work."));
  markers();
  selection();
  renderWork();
  map.open(next);
  workMenu ??= new WorkMenu(request, action, message, client);
  workMenu.refresh(next);
  carePanel ??= new CarePanel(action, client);
  carePanel.refresh(next);
  housing ??= new Housing(action, client);
  housing.refresh(next);
  relationships ??= new Relationships(action, client);
  relationships.refresh(next);
  settlement ??= new Settlement(action);
  settlement.refresh(next);
}

async function action(verb, fields, success) {
  if (working) return;
  resumeGeneration++;
  working = true;
  selection();
  renderWork();
  try {
    const response = await request("action", { action: verb, requestId: crypto.randomUUID(), ...fields });
    const updated = await response.json();
    refresh(updated);
    message(updated.actionNotice ?? success);
  } catch (error) {
    message(error.message, true);
  } finally {
    working = false;
    selection();
    renderWork();
  }
}

function tabTicket(value) {
  try {
    if (value === undefined) return sessionStorage.getItem(tabSlot);
    if (value) sessionStorage.setItem(tabSlot, value);
    else sessionStorage.removeItem(tabSlot);
    return value;
  } catch (error) {
    if (!(error instanceof DOMException)) throw error;
    return null;
  }
}

async function showVillage(next) {
  const received = performance.now();
  if (!client) {
    message("Starting the .NET browser client...");
    try {
      const { startClient } = await import("./dotnet/client.js");
      client = await startClient();
    } catch (error) {
      throw new Error(`Could not start the .NET client. Publish src/VillageLife.Client and reload. ${error.message}`);
    }
  }
  client.api.SetHidden(document.hidden, performance.now());
  music.setHidden(document.hidden);
  map ??= new Terrain($("terrain"), $("viewport"),
    async (area, x, y) => (await request(`terrain/${area}/${x}/${y}`)).arrayBuffer(),
    (text, error = false) => {
      const status = $("terrain-status");
      status.textContent = text;
      status.dataset.error = String(error);
    }, positionMarkers, loadFrame,
    async id => (await request(`avatar/${id}`)).json(),
    async () => (await request("environment/river")).arrayBuffer(), client);
  $("play").hidden = false;
  working = false;
  refresh(next, received);
}

async function openVillage(resuming) {
  if (working) return;
  working = true;
  message("Opening the local play copy...");
  try {
    if (!resuming) {
      key = $("key").value.trim();
      const grant = await (await request("unlock", {})).json();
      key = grant.ticket;
    }
    const response = await request("village");
    previewInstance = response.headers.get("X-Village-Instance");
    const next = await response.json();
    if (next.tutorial) {
      const checkpoint = next.tutorial.activeSequence;
      if (!Number.isSafeInteger(checkpoint) || checkpoint < 0) throw new Error("Invalid tutorial checkpoint.");
      $("village-name").textContent = "Tutorial";
      $("village-details").textContent = modes[next.mode];
      $("tutorial-checkpoint").textContent = `Saved checkpoint: ${checkpoint}`;
      $("tutorial").hidden = false;
    } else {
      await showVillage(next);
    }
    $("summary").hidden = false;
    $("key").value = "";
    $("open").hidden = true;
    const keep = !resuming && $("keep-tab").checked;
    const stored = resuming || tabTicket(keep ? key : "");
    const opened = next.tutorial ? "Your progress has not been advanced." : "Changes are saved to the local play copy.";
    message(keep && !stored ? "Tab storage is blocked; re-enter the key after refreshing." : opened);
  } catch (error) {
    key = "";
    if (resuming && error.status === 401) tabTicket("");
    message(resuming && error.status === 401 ? "This tab expired. Enter the play-copy key again." : error.message, true);
  } finally {
    working = false;
  }
}

$("open").addEventListener("submit", event => {
  event.preventDefault();
  void openVillage(false);
});
$("lock").addEventListener("click", () => {
  music.dispose();
  tabTicket("");
  key = "";
  location.reload();
});
$("reload-preview").addEventListener("click", () => location.reload());
async function checkPreview() {
  if (!previewInstance || document.hidden || !$("open").hidden) return;
  const notice = $("preview-notice");
  try {
    const response = await fetch(new URL("./api/health", import.meta.url), {
      cache: "no-store", credentials: "omit", signal: AbortSignal.timeout(3000),
    });
    if (!response.ok) throw new Error("Preview health request failed.");
    const state = await response.json();
    notice.hidden = state.instance === previewInstance;
    if (!notice.hidden) notice.querySelector("span").textContent = "The preview restarted. Reload to see the current build.";
  } catch {
    notice.hidden = false;
    notice.querySelector("span").textContent = "The local preview is not responding. Your last saved actions are on the server.";
  }
}
setInterval(() => { void checkPreview(); }, 15000);

async function resumeVillage() {
  if (!village || working) return;
  const generation = ++resumeGeneration;
  const current = () => generation === resumeGeneration && !document.hidden && !!key;
  try {
    const response = await request("village");
    const next = await response.json();
    // A user action or a newer refresh can overtake the resume request.
    if (!current()) return;
    if (response.headers.get("X-Village-Instance") !== previewInstance) {
      await checkPreview();
      return;
    }
    if (next.tutorial) return location.reload();
    refresh(next);
  } catch (error) {
    if (current()) message(`Could not refresh the village after resuming: ${error.message}`, true);
  }
}

document.addEventListener("visibilitychange", () => {
  client?.api.SetHidden(document.hidden, performance.now());
  music.setHidden(document.hidden);
  if (!document.hidden) {
    if (village) void resumeVillage();
    else void checkPreview();
  }
});

$("villager").addEventListener("change", selection);
$("source").addEventListener("change", selection);
$("gather").addEventListener("click", () => void action("gather",
  { villager: $("villager").value, source: $("source").value }, "Gathering started."));
$("rename").addEventListener("submit", event => {
  event.preventDefault();
  void action("rename", { villager: $("villager").value, name: $("name").value }, "Villager renamed.");
});
$("center").addEventListener("click", () => map.savedView());
$("fit").addEventListener("click", () => map.fit());
$("zoom-in").addEventListener("click", () => map.zoom(1.2));
$("zoom-out").addEventListener("click", () => map.zoom(1 / 1.2));
setInterval(() => {
  if (!village || document.hidden) return;
  renderWork();
  workMenu?.tick();
  carePanel?.tick();
  relationships?.tick();
  if (housing?.root.open) housing.timer();
}, 250);
key = tabTicket() || "";
if (key) void openVillage(true);
