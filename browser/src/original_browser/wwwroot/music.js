export class Music {
  constructor(audio, button, request, message) {
    this.audio = audio;
    this.button = button;
    this.request = request;
    this.message = message;
    this.hidden = false;
    this.generation = 0;
    button.addEventListener("click", () => void this.open());
  }

  refresh(view) {
    if (this.area !== view.area || !view.music) this.dispose();
    this.area = view.area;
    this.button.hidden = !view.music || !!this.url;
  }

  async open() {
    if (this.button.disabled || this.button.hidden) return;
    this.button.disabled = true;
    const generation = this.generation;
    try {
      const blob = await (await this.request("music")).blob();
      if (generation !== this.generation) return;
      this.url = URL.createObjectURL(blob);
      this.audio.src = this.url;
      this.audio.hidden = false;
      this.button.hidden = true;
      if (!this.hidden) await this.play();
    } catch (error) {
      if (generation === this.generation) this.message(error.message, true);
    } finally {
      if (generation === this.generation) this.button.disabled = false;
    }
  }

  async play() {
    const generation = this.generation;
    try {
      await this.audio.play();
    } catch (error) {
      if (generation !== this.generation || (this.hidden && error.name === "AbortError")) return;
      if (error.name === "NotAllowedError") this.message("Use the audio player to start the original music.");
      else this.message(error.message, true);
    }
  }

  setHidden(hidden) {
    if (this.hidden === hidden) return;
    this.hidden = hidden;
    if (hidden) {
      this.resume = !!this.url && !this.audio.paused && !this.audio.ended;
      if (this.resume) this.audio.pause();
    } else if (this.resume) {
      this.resume = false;
      void this.play();
    }
  }

  dispose() {
    this.generation++;
    this.resume = false;
    this.button.disabled = false;
    this.button.hidden = true;
    if (!this.url) return;
    this.audio.pause();
    this.audio.removeAttribute("src");
    this.audio.load();
    this.audio.hidden = true;
    URL.revokeObjectURL(this.url);
    this.url = null;
  }
}
