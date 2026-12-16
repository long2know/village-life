export class Settlement {
  constructor(act) {
    const root = document.createElement("details");
    root.id = "settlement";
    root.innerHTML = `<summary>Visit, settle and move</summary>
      <p class="gate"></p><button class="unlock" type="button">Unlock next village</button>
      <label for="move-to">Other unlocked villages</label><select id="move-to"></select>
      <button class="visit" type="button">Visit village</button>
      <button class="move" type="button">Move selected villager there</button>`;
    this.root = root;
    this.target = root.querySelector("#move-to");
    this.unlock = root.querySelector(".unlock");
    this.visit = root.querySelector(".visit");
    this.move = root.querySelector(".move");
    this.unlock.addEventListener("click", () => void act("unlock-next-area", { area: this.view.settlement.unlock.id }));
    this.visit.addEventListener("click", () => void act("visit-area", { area: Number(this.target.value) }));
    this.move.addEventListener("click", () => {
      const villager = document.querySelector("#villager");
      if (!villager.value || !this.target.value) return;
      if (confirm(`Move ${villager.selectedOptions[0].text} to ${this.target.selectedOptions[0].text}? Their current bed will be released.`)) {
        void act("move-resident", { villager: villager.value, area: Number(this.target.value) });
      }
    });
    document.querySelector("#npc-dates").after(root);
  }

  refresh(view) {
    this.view = view;
    const options = view.settlement;
    this.root.hidden = !options;
    if (!options) return;
    const unlock = options.unlock;
    this.root.querySelector(".gate").textContent = unlock ? `${unlock.name} unlocks at village level ${unlock.level}.` :
      "No further original area is supported by this revival server.";
    this.unlock.hidden = !unlock;
    this.unlock.disabled = !unlock || view.level < unlock.level;
    const previous = this.target.value;
    this.target.replaceChildren(...options.targets.map(area => new Option(area.name, String(area.id))));
    if (options.targets.some(area => String(area.id) === previous)) this.target.value = previous;
    this.visit.disabled = !this.target.value;
    this.move.disabled = !this.target.value || !document.querySelector("#villager").value;
  }
}
