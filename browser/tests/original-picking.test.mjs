import assert from "node:assert/strict";
import test from "node:test";
import { Terrain } from "../src/original_browser/wwwroot/terrain.js";

test("map taps select the frontmost opaque texel, including a rotated part", () => {
  const pose = { w: 2, h: 2 };
  const back = { id: "site", left: 0, top: 0, ux: 20, uy: 0, vx: 0, vy: 20, pose,
    image: { mask: Uint8Array.of(0b1111) } };
  const front = { id: "worker", left: 20, top: 0, ux: 0, uy: 20, vx: -20, vy: 0, pose,
    image: { mask: Uint8Array.of(0b0001) } };
  const surface = { hits: [back, front] };
  assert.equal(Terrain.prototype.pick.call(surface, 15, 5), "worker");
  assert.equal(Terrain.prototype.pick.call(surface, 5, 5), "site");
  assert.equal(Terrain.prototype.pick.call(surface, 25, 5), null);
});
