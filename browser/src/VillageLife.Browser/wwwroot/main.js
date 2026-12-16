import { openCheckpoints } from "./checkpoints.js";
import { World } from "./world.js";

const id = name => document.getElementById(name);
const set = (name, value) => {
  const element = id(name);
  const text = String(value);
  if (element.textContent !== text) element.textContent = text;
};
const chapterNames = [
  ["Start a settlement", "Pick a site, assign a villager and collect the result when the work is ready. Gather four timber for a cottage."],
  ["Raise the cottage", "Assign a villager at Hearth clearing. The finished cottage makes meals more restorative and expands your pantry."],
  ["Open the far bank", "Gather six timber and repair the brook crossing. Fish and fertile ground wait on the far bank."],
  ["Plant a garden", "Use the new crossing to fish and plant Garden terrace. The garden uses two timber and three water."],
  ["Grow the household", "Set aside four food and four water, then visit Evening hearth to welcome a child."],
  ["Willowbank is growing", "You finished the first chapter. Keep the household fed, harvest the garden and grow to four villagers."],
];
const supplies = { food: "food", water: "water", wood: "timber" };
const duration = (end, now) => Math.max(0, Math.ceil((end - now) / 1000));
const formatStock = stock => Object.keys(supplies)
  .filter(key => stock[key]).map(key => `${stock[key]} ${supplies[key]}`).join(", ");

let api, world, checkpoint, view, redraw, refresh;
let selectedSite = "pine", selectedResident = "bram", renaming = null;
let workerOptions = "";
const siteButtons = new Map();
const residentButtons = new Map();

function button(text, action) {
  const element = document.createElement("button");
  element.type = "button";
  element.textContent = text;
  element.addEventListener("click", action);
  return element;
}

function chooseSite(site) {
  selectedSite = site;
  set("notice", "");
  update();
}

function setupSites() {
  for (const { id: key, title } of view.sites) {
    const label = button(title, () => chooseSite(key));
    const list = button(title, () => chooseSite(key));
    label.className = "map-site";
    label.dataset.site = key;
    list.dataset.site = key;
    id("map-labels").append(label);
    id("sites").append(list);
    siteButtons.set(key, { label, list });
  }
}

function update() {
  view = JSON.parse(api.Read(Date.now()));
  const { village, now, capacity } = view;
  for (const key of Object.keys(supplies)) set(key, `${village.stock[key]}/${capacity}`);
  set("morale", `${village.morale}%`);
  set("meal", `${duration(village.nextMeal, now)}s`);
  set("chapter", view.chapter === 5 ? "Chapter complete" : `Village journal / ${view.chapter + 1}`);
  set("goal", chapterNames[view.chapter][0]);
  set("goal-detail", chapterNames[view.chapter][1]);
  set("banks", village.crossing ? "Both banks open" : "Meadow");
  set("household-detail", `${village.residents.length} villagers. Each meal uses 1 food and 1 water per person.`);
  for (const site of view.sites) {
    const buttons = siteButtons.get(site.id);
    if (!buttons) continue;
    for (const item of [buttons.label, buttons.list]) {
      item.setAttribute("aria-pressed", String(site.id === selectedSite));
      item.dataset.locked = String(!!site.lock);
      item.dataset.work = !site.work ? "idle" : site.work.end <= now ? "ready" : "working";
    }
  }
  for (const person of village.residents) {
    if (!residentButtons.has(person.id)) {
      const control = button("", () => {
        renaming = person.id;
        const current = view.village.residents.find(item => item.id === person.id);
        if (current.grownAt <= view.now) selectedResident = person.id;
        id("resident-name").value = current.name;
        id("rename").hidden = false;
        id("resident-name").focus();
        update();
      });
      control.className = "resident";
      control.dataset.resident = person.id;
      control.append(document.createElement("b"), document.createElement("small"));
      id("residents").append(control);
      residentButtons.set(person.id, control);
    }
    const control = residentButtons.get(person.id);
    const work = village.work.find(item => item.resident === person.id);
    const grown = person.grownAt <= now;
    control.firstElementChild.textContent = person.name;
    control.lastElementChild.textContent = !grown ? `Child / ${duration(person.grownAt, now)}s` :
      work ? `${person.skill} / ${work.end <= now ? "Ready" : "Busy"}` : person.skill;
    control.setAttribute("aria-pressed", String(person.id === selectedResident));
  }

  const site = view.sites.find(item => item.id === selectedSite);
  set("site-title", site.title);
  set("site-description", site.description);
  const progress = id("progress"), action = id("work-action"), assignment = id("assignment");
  const cancel = id("cancel-work");
  const cancelFocused = document.activeElement === cancel;
  cancel.hidden = !site.work || site.work.end <= now;
  progress.hidden = site.work === null;
  assignment.hidden = !!(site.work || site.lock || !site.action);
  action.hidden = !site.action && !site.work;
  if (site.work) {
    const { start, end, resident, pending } = site.work;
    const actor = village.residents.find(person => person.id === resident);
    const left = duration(end, now);
    progress.value = Math.max(0, Math.min(100, (now - start) / (end - start) * 100));
    set("work-detail", left ? `${actor.name} is working. ${left}s left.` :
      `${actor.name} finished.${formatStock(pending) ? ` Ready: ${formatStock(pending)}.` : ""}`);
    action.disabled = left !== 0;
    set("work-action", left ? "Working..." : "Collect");
    if (!left && cancelFocused) action.focus();
    return;
  }
  if (site.lock || !site.action) {
    set("work-detail", site.lock || "This project is complete.");
    action.disabled = true;
    set("work-action", site.action);
    return;
  }

  const adults = village.residents.filter(person => person.grownAt <= now);
  const busy = new Set(village.work.map(work => work.resident));
  const options = adults.map(person => [person.id, `${person.name} / ${person.skill}`, busy.has(person.id)]);
  const signature = JSON.stringify(options);
  const worker = id("worker");
  if (signature !== workerOptions) {
    workerOptions = signature;
    worker.replaceChildren(...options.map(([value, title, disabled]) => {
      const option = new Option(disabled ? `${title} (busy)` : title, value);
      option.disabled = disabled;
      return option;
    }));
  }
  if (busy.has(selectedResident) || !adults.some(person => person.id === selectedResident)) {
    selectedResident = adults.find(person => !busy.has(person.id))?.id ?? "";
  }
  worker.value = selectedResident;
  const cost = formatStock(site.cost), reward = formatStock(site.reward);
  const hasStock = Object.keys(supplies).every(key => village.stock[key] >= site.cost[key]);
  const skilled = adults.find(person => person.id === selectedResident)?.skill === site.skill;
  set("work-detail", [
    skilled ? `${site.seconds * .75}s (${site.skill} bonus)` : `${site.seconds}s / faster with ${site.skill}`,
    cost ? `Needs ${cost}` : "", reward ? `Yields ${reward}` : "",
    !hasStock ? "Gather supplies first" : !selectedResident ? "Collect work to free a villager" : "",
  ].filter(Boolean).join(" / "));
  action.disabled = !hasStock || !selectedResident;
  set("work-action", site.action);
}

function perform(verb, value = "", resident = selectedResident) {
  const result = JSON.parse(api.Perform(verb, selectedSite, resident, value, Date.now()));
  id("notice").dataset.error = String(!result.changed);
  set("notice", result.message);
  if (result.changed) checkpoint.save();
  update();
  return result.changed;
}

function draw(time) {
  world.draw(view, selectedSite, time);
  for (const site of view.sites) {
    const [x, y] = world.marker(site);
    const label = siteButtons.get(site.id).label;
    label.style.left = `${x}px`;
    label.style.top = `${y}px`;
  }
  redraw = requestAnimationFrame(draw);
}

function mapControls() {
  const map = id("map");
  let drag;
  map.addEventListener("pointerdown", event => {
    if (event.button !== 0 || event.target.closest("button") || drag) return;
    drag = { id: event.pointerId, x: event.clientX, y: event.clientY, distance: 0 };
    map.setPointerCapture(event.pointerId);
  });
  map.addEventListener("pointermove", event => {
    if (drag?.id !== event.pointerId) return;
    const dx = event.clientX - drag.x, dy = event.clientY - drag.y;
    world.move(dx, dy);
    drag.distance += Math.abs(dx) + Math.abs(dy);
    drag.x = event.clientX;
    drag.y = event.clientY;
  });
  map.addEventListener("pointerup", event => {
    if (drag?.id !== event.pointerId) return;
    if (drag.distance < 8) {
      const bounds = map.getBoundingClientRect();
      const [x, y] = [event.clientX - bounds.left, event.clientY - bounds.top];
      const nearest = view.sites.map(site => {
        const point = world.project(site.x, site.y, .24);
        return [Math.hypot(point[0] - x, point[1] - y), site];
      }).sort(([a], [b]) => a - b)[0];
      if (nearest[0] < 34) chooseSite(nearest[1].id);
    }
    drag = null;
  });
  map.addEventListener("lostpointercapture", () => { drag = null; });
  map.addEventListener("wheel", event => {
    if (!event.ctrlKey) return;
    event.preventDefault();
    world.magnify(event.deltaY > 0 ? 1 / 1.12 : 1.12);
  }, { passive: false });
  map.addEventListener("keydown", event => {
    if (event.target !== map) return;
    const moves = { ArrowUp: [0, 24], ArrowDown: [0, -24], ArrowLeft: [24, 0], ArrowRight: [-24, 0] };
    if (moves[event.key]) world.move(...moves[event.key]);
    else if (event.key === "+" || event.key === "=") world.magnify(1.15);
    else if (event.key === "-") world.magnify(1 / 1.15);
    else if (event.key === "Home") world.center();
    else return;
    event.preventDefault();
  });
  id("zoom-in").addEventListener("click", () => world.magnify(1.18));
  id("zoom-out").addEventListener("click", () => world.magnify(1 / 1.18));
  id("center").addEventListener("click", () => world.center());
}

function fail(error) {
  cancelAnimationFrame(redraw);
  clearInterval(refresh);
  id("boot").hidden = false;
  id("play").hidden = true;
  set("save-status", "Village not open");
  set("boot", `Willowbank could not open: ${error.message ?? error}`);
}

async function start() {
  world = new World(id("world"));
  const { dotnet } = await import("./_framework/dotnet.js");
  const runtime = await dotnet.withDiagnosticTracing(false).create();
  const exports = await runtime.getAssemblyExports(runtime.getConfig().mainAssemblyName);
  api = exports.VillageLife.Browser.Browser;
  await runtime.runMain();
  checkpoint = await openCheckpoints(api, message => set("save-status", message));
  update();
  setupSites();
  mapControls();
  id("hub").hidden = new URL(".", import.meta.url).pathname === "/";
  id("boot").hidden = true;
  id("play").hidden = false;
  id("work-action").addEventListener("click", () => {
    const site = view.sites.find(item => item.id === selectedSite);
    perform(site.work ? "collect" : "start");
  });
  id("cancel-work").addEventListener("click", () => {
    if (perform("cancel")) id("work-action").focus();
  });
  id("worker").addEventListener("change", event => { selectedResident = event.target.value; update(); });
  id("rename").addEventListener("submit", event => {
    event.preventDefault();
    if (perform("rename", id("resident-name").value, renaming)) id("rename").hidden = true;
  });
  id("close-rename").addEventListener("click", () => { id("rename").hidden = true; });
  id("world").addEventListener("webglcontextlost", () => fail(new Error("The WebGL2 context was lost. Reload to continue.")));
  update();
  redraw = requestAnimationFrame(draw);
  refresh = setInterval(update, 180);
}

start().catch(fail);
