export class Housing {
  constructor(act, clock) {
    this.clock = clock;
    this.act = act;
    const root = document.createElement("details");
    root.id = "housing";
    root.innerHTML = `<summary>Shelters and beds</summary>
      <label for="home">Shelter</label><select id="home"></select>
      <p>Moving a resident frees their previous bed. Emptying the last bed stops the shelter's happiness timer.</p>
      <ul class="beds"></ul><p class="timer"></p><button class="claim" type="button"></button>`;
    this.root = root;
    this.home = root.querySelector("#home");
    this.claim = root.querySelector(".claim");
    this.resident = document.querySelector("#villager");
    this.home.addEventListener("change", () => this.update());
    this.resident.addEventListener("change", () => this.update());
    this.claim.addEventListener("click", () => {
      const current = this.selected();
      if (!current) return;
      void act(current.readyAt ? "claim-shelter-happiness" : "start-shelter-timer", { home: current.id },
        current.readyAt ? "Shelter happiness collected." : "Shelter happiness timer started.");
    });
    document.querySelector("#care").after(root);
  }

  refresh(view) {
    this.view = view;
    const previous = this.home.value;
    this.home.replaceChildren(...view.homes.map(h => new Option(h.name, h.id)));
    if (view.homes.some(h => h.id === previous)) this.home.value = previous;
    this.home.disabled = !view.homes.length;
    this.update();
  }

  selected() { return this.view?.homes.find(h => h.id === this.home.value); }

  select(id) {
    if (!this.view.homes.some(h => h.id === id)) return false;
    this.home.value = id;
    this.root.open = true;
    this.update();
    this.home.focus({ preventScroll: true });
    return true;
  }

  update() {
    const home = this.selected();
    const list = this.root.querySelector(".beds");
    list.replaceChildren();
    if (!home) list.textContent = "No shelters with saved beds in this village.";
    for (const bed of home?.beds ?? []) {
      const row = document.createElement("li"), ctrl = document.createElement("button");
      const name = this.view.entities.find(e => e.id === bed.occupant)?.name;
      const label = bed.slot == null ? "Bed" : `Slot ${bed.slot}`;
      row.textContent = `${label}: ${bed.occupant ? name || "Occupied" : "Empty"}`;
      ctrl.type = "button";
      ctrl.textContent = bed.occupant ? "Empty bed" : "Assign selected villager";
      ctrl.disabled = !bed.occupant && !this.resident.value;
      ctrl.addEventListener("click", () => void this.act(bed.occupant ? "empty-bed" : "assign-bed",
        { home: home.id, bed: bed.id, villager: bed.occupant || this.resident.value },
        bed.occupant ? "Bed emptied." : "Resident assigned to the bed."));
      row.append(ctrl);
      list.append(row);
    }
    this.claim.hidden = !home?.beds.some(b => b.occupant);
    this.claim.textContent = home?.readyAt ? "Collect shelter happiness" : "Start shelter happiness timer";
    this.timer();
  }

  timer() {
    const ready = this.selected()?.readyAt;
    const now = this.clock.now();
    this.claim.disabled = !!ready && ready > now;
    this.root.querySelector(".timer").textContent = !ready ? "" : ready > now
      ? `Happiness ready at ${new Date(ready * 1000).toLocaleString()}.` : "Shelter happiness is ready.";
  }
}
