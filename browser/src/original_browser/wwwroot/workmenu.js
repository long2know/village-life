// The choices, requirements, and costs come from the selected save and the
// original tables. Only the server can start work or grant its harvest.
export class WorkMenu {
  constructor(request, action, report, clock) {
    this.clock = clock;
    this.request = request;
    this.action = action;
    this.report = report;
    this.generation = 0;
    this.rows = [];
    const root = document.createElement("details");
    root.id = "production";
    root.innerHTML = `<summary>Craft, build, farm and learn</summary>
      <label for="work-mode">Activity</label><select id="work-mode">
        <option value="work">Work at a site</option><option value="learn">Learn a material</option></select>
      <label for="station">Work site</label><select id="station"></select>
      <form><label for="recipe-search">Find a recipe or material</label>
      <input type="search" id="recipe-search" maxlength="80"><button>Search</button></form>
      <label for="recipe">Recipe or project</label><select id="recipe"></select>
      <div><button type="button" class="previous">Previous</button> <span class="page"></span>
      <button type="button" class="next">Next</button></div>
      <p class="cost"></p><button id="production-start" type="button">Start work</button>`;
    document.getElementById("gather").after(root);
    this.root = root;
    this.mode = root.querySelector("#work-mode");
    this.station = root.querySelector("#station");
    this.search = root.querySelector("#recipe-search");
    this.recipe = root.querySelector("#recipe");
    this.submit = root.querySelector("#production-start");
    root.addEventListener("toggle", () => { if (root.open) void this.load(0); });
    this.mode.addEventListener("change", () => {
      this.station.hidden = this.root.querySelector("label[for=station]").hidden = this.mode.value === "learn";
      this.search.value = "";
      void this.load(0);
    });
    this.station.addEventListener("change", () => {
      this.search.value = "";
      void this.load(0);
    });
    root.querySelector("form").addEventListener("submit", event => { event.preventDefault(); void this.load(0); });
    root.querySelector(".previous").addEventListener("click", () => void this.load(this.offset - this.size));
    root.querySelector(".next").addEventListener("click", () => void this.load(this.offset + this.size));
    this.recipe.addEventListener("change", () => this.describe());
    document.getElementById("villager").addEventListener("change", () => this.describe());
    this.submit.addEventListener("click", () => {
      if (this.mode.value === "learn") {
        const row = this.rows.find(r => String(r.id) === this.recipe.value);
        if (row) void this.action(row.ends ? "finish-learning" : "learn", { material: row.id },
          row.ends ? "Original material learned." : "Original learning started.");
      } else {
        void this.action("produce", { station: this.station.value, task: Number(this.recipe.value),
          villager: document.getElementById("villager").value }, "Original work started.");
      }
    });
  }

  refresh(view) {
    this.view = view;
    this.generation++;
    const sites = [...(view.stations ?? [])].sort((a, b) => Number(b.kind === "workshop") - Number(a.kind === "workshop"));
    const previous = this.station.value;
    this.station.replaceChildren(...sites.map(site => new Option(site.name, site.id)));
    if (sites.some(site => site.id === previous)) this.station.value = previous;
    if (this.root.open) void this.load(previous === this.station.value ? this.offset || 0 : 0);
  }

  selectSite(id) {
    if (!this.view?.stations?.some(site => site.id === id)) return false;
    const wasOpen = this.root.open;
    this.mode.value = "work";
    this.station.hidden = this.root.querySelector("label[for=station]").hidden = false;
    this.station.value = id;
    this.search.value = "";
    this.root.open = true;
    if (wasOpen) void this.load(0);
    this.station.focus({ preventScroll: true });
    return true;
  }

  async load(offset) {
    const generation = ++this.generation;
    const previous = this.recipe.value;
    this.rows = [];
    this.recipe.replaceChildren();
    this.submit.disabled = true;
    const learn = this.mode.value === "learn";
    this.root.querySelector(".cost").textContent = "Reading the original catalogue...";
    this.root.querySelector(".previous").disabled = this.root.querySelector(".next").disabled = true;
    if (!learn && !this.station.value) {
      this.root.querySelector(".cost").textContent = "No work site in this area.";
      this.root.querySelector(".page").textContent = "";
      return;
    }
    try {
      const fields = { offset, query: this.search.value.trim() };
      if (!learn) fields.station = this.station.value;
      const response = await this.request(learn ? "materials" : "recipes", fields);
      const menu = await response.json();
      if (generation !== this.generation) return;
      this.rows = learn ? menu.materials : menu.recipes;
      this.offset = menu.offset;
      this.size = menu.pageSize;
      this.recipe.replaceChildren(...this.rows.map(row => new Option(row.name, String(row.id))));
      if (this.rows.some(row => String(row.id) === previous)) this.recipe.value = previous;
      this.root.querySelector(".page").textContent = menu.count ? `${offset + 1}–${offset + this.rows.length} of ${menu.count}` : "No results";
      this.root.querySelector(".previous").disabled = offset === 0;
      this.root.querySelector(".next").disabled = offset + this.rows.length >= menu.count;
      this.describe();
    } catch (error) {
      if (generation !== this.generation) return;
      this.root.querySelector(".cost").textContent = "Could not read the original catalogue.";
      this.report(error.message, true);
    }
  }

  describe() {
    const row = this.rows.find(item => String(item.id) === this.recipe.value);
    const actor = document.getElementById("villager").value;
    const person = this.view?.entities.find(entity => entity.id === actor && entity.kind === "villager_type");
    if (!row) {
      this.submit.disabled = true;
      this.root.querySelector(".cost").textContent = "No matching recipe at this site.";
      return;
    }
    if (this.mode.value === "learn") {
      const left = row.ends ? this.clock.remaining(row.ends) : 0;
      this.root.querySelector(".cost").textContent = row.blocked || (left ? `${left}s left` : `${row.seconds}s to learn`);
      this.submit.textContent = row.ends ? "Finish learning" : "Start learning";
      this.submit.disabled = !!row.blocked || left > 0;
      return;
    }
    this.submit.textContent = "Start work";
    const costs = row.requirements.map(input =>
      `${input.name}: ${input.have}/${input.need}${input.use ? ` (uses ${input.use})` : ""}`);
    this.root.querySelector(".cost").textContent = [
      `${row.seconds}s base time.`, ...costs, row.blocked || "", person?.canWork ? "" : "Choose a working-age villager.",
    ].filter(Boolean).join(" ");
    this.submit.disabled = !person?.canWork || !!row.blocked;
  }

  tick() {
    if (this.root.open && this.mode.value === "learn" && this.rows.some(r => r.ends)) this.describe();
  }
}
