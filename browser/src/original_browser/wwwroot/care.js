function button(name, perform) {
  const control = document.createElement("button");
  control.type = "button";
  control.textContent = name;
  control.addEventListener("click", perform);
  return control;
}

export class CarePanel {
  constructor(act, clock) {
    this.clock = clock;
    this.act = act;
    const root = document.createElement("details");
    root.id = "care";
    root.innerHTML = `<summary>Household, happiness and quests</summary>
      <p class="person-stats"></p><p class="relations"></p>
      <div class="family"><span></span></div><h3>Wishes</h3>
      <div class="check"></div><ul class="wishes"></ul><div class="collect"></div>
      <h3>Fire sites</h3><ul class="fires"></ul>
      <h3>Shrine</h3><p class="shrine"></p><div class="claim"></div>
      <h3>Saved quests</h3><ul class="quests"></ul>`;
    this.root = root;
    for (const [group, label] of [["food", "Check food"], ["water", "Check water"], ["shelter", "Check shelter"],
      ["family", "Check family wishes"], ["warmth", "Check warmth"]]) {
      root.querySelector(".check").append(button(label, () => void act("check-wishes", { group }, "Wishes updated.")));
    }
    this.collect = button("Collect happiness", () =>
      void act("collect-happiness", { villager: document.querySelector("#villager").value }, "Happiness collected at the shrine."));
    this.level = button("Claim earned level", () => void act("shrine-level", {}, "Level claimed."));
    this.tryFamily = button("Try for a baby", () => void act("try-family", { villager: document.querySelector("#villager").value }));
    this.birth = button("Welcome newborns", () => void act("birth", { villager: document.querySelector("#villager").value }));
    root.querySelector(".family").append(this.tryFamily, this.birth);
    root.querySelector(".collect").append(this.collect);
    root.querySelector(".claim").append(this.level);
    document.querySelector("#production").after(root);
    document.querySelector("#villager").addEventListener("change", () => this.update());
    root.addEventListener("toggle", () => { if (root.open && this.view?.care) this.update(); });
  }

  refresh(view) {
    this.view = view;
    this.lastClock = view.clock;
    this.root.hidden = !view.care;
    if (view.care) this.update();
  }

  update() {
    const { care, entities } = this.view;
    const villager = document.querySelector("#villager").value;
    const person = entities.find(e => e.id === villager && e.kind === "villager_type");
    this.root.querySelector(".person-stats").textContent = person ? [
      person.name, person.age == null ? "" : `Age ${person.age}`,
      person.energy == null ? "" : `Energy ${person.energy}/${person.maxEnergy}`, `Happiness ${person.happiness}`,
    ].filter(Boolean).join(" · ") : "No villager selected";
    this.collect.disabled = !person?.happiness;
    this.family = this.view.families?.[villager];
    this.root.querySelector(".relations").textContent = this.family?.relations
      .map(row => `${row.relation}: ${row.name}`).join(" · ") || "";
    this.familyState();
    this.root.querySelector(".shrine").textContent = `Level ${this.view.level} · ${care.shrineXp}/${care.nextXp} XP`;
    this.level.disabled = !care.hasNextLevel || care.shrineXp < care.nextXp;
    const wishes = care.wishes.filter(w => w.villager === villager);
    this.root.querySelector(".wishes").replaceChildren(...wishes.map(wish => {
      const row = document.createElement("li");
      row.textContent = `${wish.category}: ${wish.name}`;
      if (wish.canServe) {
        const serve = button(`Give 1 (${wish.stock} in store)`, () =>
          void this.act("serve-wish", { villager, wish: wish.id, material: wish.material }, "Wish fulfilled."));
        serve.disabled = wish.stock < 1;
        row.append(serve);
      }
      return row;
    }));
    if (!wishes.length) this.root.querySelector(".wishes").textContent = "No outstanding wishes for this villager.";
    const now = this.clock.now();
    this.root.querySelector(".fires").replaceChildren(...care.fires.map(fire => {
      const row = document.createElement("li"), burning = fire.ends > now;
      const cost = fire.requirements.map(r => `${r.name} ${r.have}/${r.need}`).join(", ");
      row.textContent = `${fire.name} · ${burning ? `burning until ${new Date(fire.ends * 1000).toLocaleTimeString()}` :
        `${fire.burnSeconds}s burn · ${cost || "no materials"}`}`;
      const control = button(burning ? `Refuel (${fire.refuelCost} ${fire.refuelMaterial})` : "Light",
        () => void this.act(burning ? "refuel-fire" : "light-fire", { fire: fire.id, villager },
          burning ? "The fire was refueled." : "The village fire is lit."));
      control.disabled = burning ? fire.refuelStock < fire.refuelCost : !person?.canWork || fire.requirements.some(r => r.have < r.need);
      row.append(control);
      return row;
    }));
    this.root.querySelector(".quests").replaceChildren(...care.quests.map(quest => {
      const row = document.createElement("li");
      row.textContent = `${quest.name} · ${quest.target} × ${quest.amount}`;
      row.append(button("Claim", () => void this.act("finish-quest", { quest: quest.id }, "Quest claimed.")));
      return row;
    }));
    if (!care.quests.length) this.root.querySelector(".quests").textContent = "No active quests in this save.";
  }

  familyState() {
    const family = this.family;
    const left = this.clock.remaining(family?.readyAt ?? 0);
    const retry = this.clock.remaining(family?.retryAt ?? 0);
    this.tryFamily.hidden = !family?.canTry;
    this.birth.hidden = !family?.readyAt;
    this.birth.disabled = left > 0;
    this.root.querySelector(".family span").textContent = family?.readyAt
      ? left ? `Birth in ${left}s. ` : "Birth is ready. "
      : retry ? `Family retry in ${retry}s. ` : family?.awaitingWish ? "Check family wishes to continue. " : "";
  }

  tick() {
    if (this.root.open && (this.family?.readyAt || this.family?.retryAt)) this.familyState();
    const now = this.clock.now();
    if (this.root.open && this.view?.care?.fires.some(f => this.lastClock < f.ends && f.ends <= now)) this.update();
    this.lastClock = now;
  }
}
