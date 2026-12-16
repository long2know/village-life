import assert from "node:assert/strict";
import test from "node:test";
import { Music } from "../src/original_browser/wwwroot/music.js";

function player(request = async () => new Response("sound")) {
  const messages = [];
  const audio = {
    hidden: true, paused: true, starts: 0,
    async play() { this.paused = false; this.starts++; },
    pause() { this.paused = true; },
    removeAttribute(name) { delete this[name]; },
    load() {},
  };
  const button = new EventTarget();
  const music = new Music(audio, button, request, (...args) => messages.push(args));
  music.refresh({ area: 1, music: true });
  return { audio, button, music, messages };
}

test("resume restarts only audio suspended by the page and respects manual pause", async () => {
  const { music, audio, messages } = player();
  await music.open();
  music.setHidden(true);
  music.setHidden(true);
  assert(audio.paused);
  music.setHidden(false);
  assert.equal(audio.starts, 2);
  audio.pause();
  music.setHidden(true);
  music.setHidden(false);
  assert.equal(audio.starts, 2);
  assert(audio.paused);
  assert.deepEqual(messages, []);
  music.dispose();
});

test("a late response cannot replace another area's music and lock releases the blob", async t => {
  const pending = Promise.withResolvers();
  let calls = 0;
  const { music, audio, button } = player(() => ++calls === 1 ? pending.promise : new Response("new"));
  const revoke = t.mock.method(URL, "revokeObjectURL");
  const old = music.open();
  music.refresh({ area: 2, music: true });
  await music.open();
  const url = audio.src;
  pending.resolve(new Response("old"));
  await old;
  assert.equal(audio.src, url);
  assert.equal(audio.starts, 1);
  music.dispose();
  assert.deepEqual(revoke.mock.calls.map(call => call.arguments), [[url]]);
  assert(audio.paused && audio.hidden && button.hidden);
  assert(!audio.src);
});

test("blocked playback leaves the audio controls available to the user", async () => {
  const { music, audio, messages } = player();
  audio.play = async () => { throw new DOMException("autoplay", "NotAllowedError"); };
  await music.open();
  assert.equal(audio.hidden, false);
  assert.match(messages[0][0], /Use the audio player/);
  music.dispose();
});
