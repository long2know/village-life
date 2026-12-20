const notes = {
  name: [392, 494],
  house: [330, 392, 440],
  shelter: [262, 330, 392, 523],
  start: [330, 294],
  cancel: [294, 220],
  collect: [494, 587],
  water: [440, 587, 659, 880],
};

export function createAudio(button, report) {
  let context;
  button.hidden = false;
  function play(cue) {
    if (context?.state !== "running" || button.ariaPressed !== "true") return;
    const now = context.currentTime;
    notes[cue]?.forEach((frequency, i) => {
      const oscillator = context.createOscillator();
      const gain = context.createGain();
      const start = now + i * .095;
      oscillator.frequency.value = frequency;
      gain.gain.setValueAtTime(0, start);
      gain.gain.linearRampToValueAtTime(.045, start + .012);
      gain.gain.exponentialRampToValueAtTime(.0001, start + .32);
      oscillator.connect(gain).connect(context.destination);
      oscillator.start(start);
      oscillator.stop(start + .33);
    });
  }
  button.addEventListener("click", async () => {
    const enable = button.ariaPressed !== "true";
    button.disabled = true;
    try {
      context ??= new AudioContext();
      if (enable) await context.resume();
      else await context.suspend();
      button.ariaPressed = String(enable);
      button.textContent = enable ? "Sound on" : "Sound off";
      if (enable) play("name");
    } catch (error) {
      report(`Sound unavailable: ${error.message}`);
    } finally {
      button.disabled = false;
    }
  });
  return play;
}
