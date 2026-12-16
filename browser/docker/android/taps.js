// A short press and release can fall between two emulated game frames.
// Keep a tap down briefly, but never delay a drag or a cancellation.
export function sustainTaps(screen) {
  let press, pending;
  function release() {
    if (!pending) return;
    const { event, timer } = pending;
    pending = null;
    clearTimeout(timer);
    screen.dispatchEvent(event);
  }

  screen.addEventListener("pointerdown", event => {
    release();
    press = event.button === 0 ? event : null;
  }, true);
  screen.addEventListener("pointermove", event => {
    if (pending?.event.pointerId === event.pointerId) event.stopImmediatePropagation();
    if (press?.pointerId === event.pointerId &&
        Math.hypot(event.clientX - press.clientX, event.clientY - press.clientY) > 5) press = null;
  }, true);
  screen.addEventListener("pointerup", event => {
    if (press?.pointerId !== event.pointerId) return;
    const remaining = 320 - (event.timeStamp - press.timeStamp);
    press = null;
    if (remaining <= 0) return;
    event.stopImmediatePropagation();
    pending = { event: new PointerEvent("pointerup", event), timer: setTimeout(release, remaining) };
  }, true);
  screen.addEventListener("lostpointercapture", event => {
    // Wasmdroid otherwise lifts the finger as soon as the real button is up.
    if (pending?.event.pointerId === event.pointerId) event.stopImmediatePropagation();
    if (press?.pointerId === event.pointerId) press = null;
  }, true);
  screen.addEventListener("pointercancel", () => { press = null; }, true);
  screen.addEventListener("blur", release);
  document.addEventListener("visibilitychange", release);
}
