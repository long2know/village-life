// Icons use the original material table's own "icon" linkage, never a
// lookalike thumbnail or a public URL for the private expansion.
export class Inventory {
  constructor(loadFrame, report) {
    this.loadFrame = loadFrame;
    this.report = report;
    this.cache = new Map();
    this.inFlight = 0;
    this.queue = [];
    this.observer = new IntersectionObserver(entries => {
      for (const { target, isIntersecting } of entries) if (isIntersecting) {
        this.observer.unobserve(target);
        this.queue.push(target);
      }
      this.pump();
    }, { rootMargin: "48px" });
  }

  icon(pose, size) {
    const canvas = document.createElement("canvas");
    canvas.setAttribute("aria-hidden", "true");
    canvas.width = pose.w;
    canvas.height = pose.h;
    canvas.style.width = `${size}px`;
    canvas.style.height = `${size}px`;
    canvas.style.objectFit = "contain";
    canvas.style.verticalAlign = "middle";
    canvas.dataset.icon = pose.id;
    this.observer.observe(canvas);
    return canvas;
  }

  async pixels(canvas) {
    const id = canvas.dataset.icon;
    if (!this.cache.has(id)) {
      if (this.cache.size >= 96) this.cache.delete(this.cache.keys().next().value);
      const task = this.loadFrame({ id, w: canvas.width, h: canvas.height }).then(({ rgba }) =>
        new ImageData(new Uint8ClampedArray(rgba.buffer, rgba.byteOffset, rgba.length), canvas.width, canvas.height));
      this.cache.set(id, task);
      task.catch(() => { if (this.cache.get(id) === task) this.cache.delete(id); });
    }
    return this.cache.get(id);
  }

  pump() {
    while (this.queue.length && this.inFlight < 2) {
      const canvas = this.queue.shift();
      if (!canvas.isConnected) continue;
      this.inFlight++;
      this.pixels(canvas).then(image => {
        if (canvas.isConnected) canvas.getContext("2d").putImageData(image, 0, 0);
      }).catch(error => { if (canvas.isConnected) this.report(error.message, true); })
        .finally(() => { this.inFlight--; this.pump(); });
    }
  }

  refresh(view) {
    this.observer.disconnect();
    this.queue = [];
    const supplies = document.querySelector("#inventory"), currency = document.querySelector("#supplies");
    const list = [], bar = [];
    for (const entry of view.inventory) {
      const line = document.createElement("li"), text = document.createElement("span");
      if (entry.icon) line.append(this.icon(entry.icon, 24));
      text.textContent = `${entry.name}: ${entry.amount}`;
      line.append(text);
      list.push(line);
      if (["323", "325", "326"].includes(String(entry.id))) {
        const counter = document.createElement("span");
        counter.title = entry.name;
        if (entry.icon) counter.append(this.icon(entry.icon, 28));
        counter.append(`${entry.name}: ${entry.amount}`);
        bar.push(counter);
      }
    }
    supplies.replaceChildren(...list);
    currency.replaceChildren(...bar);
  }
}
