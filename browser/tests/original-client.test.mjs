import assert from "node:assert/strict";
import test from "node:test";
import { startClient } from "../src/original_browser/wwwroot/dotnet/client.js";

const { api } = await startClient();

test("suspending animation does not suspend server deadlines", () => {
  api.SyncClock(100, 500);
  assert.equal(api.SecondsLeft(102, 2499), 1);
  api.SetHidden(true, 1000);
  api.SetHidden(true, 2000);
  assert.equal(api.AnimationTime(2500), 1000);
  assert.equal(api.SecondsLeft(102, 2500), 0);
  api.SetHidden(false, 5000);
  api.SetHidden(false, 5500);
  assert.equal(api.AnimationTime(6000), 2000);
  assert.equal(api.ServerTime(6000), 105.5);
  api.SyncClock(120, 6500);
  assert.equal(api.ServerTime(6750), 120.25);
});

test("zoom anchors to the pointer, with bounded pan and fit for a nonzero origin", () => {
  api.SetBounds(-100, -200, 3900, 1800);
  assert.deepEqual([...api.WholeArea(1000, 900)], [1900, 800, .25]);
  assert.deepEqual([...api.SavedView(1200, 650, 1450)], [1200, 650, .5]);
  const [x, y, scale] = api.Zoom(2, 70, -30);
  assert.equal(x + 70 / scale, 1200 + 70 / .5);
  assert.equal(y - 30 / scale, 650 - 30 / .5);
  assert.deepEqual([...api.Pan(9000, -9000)], [-100, 1800, 1]);
  assert.equal(api.Zoom(100, 0, 0)[2], 2);
  assert.equal(api.Zoom(.001, 0, 0)[2], .04);
});

test("pinch changes both center and scale without selecting a site on release", () => {
  api.SetBounds(0, 0, 2000, 2000);
  api.SavedView(1000, 1000, 2900);
  assert(api.PointerDown(10, -50, 0));
  assert(api.PointerDown(11, 50, 0));
  assert(!api.PointerDown(12, 60, 0));
  const [x, y, scale] = api.PointerMove(11, 150, 0);
  assert.deepEqual([x, y, scale], [975, 1000, 2]);
  assert(!api.PointerUp(11, 150, 0));
  assert(!api.PointerUp(10, -50, 0));
  assert(api.PointerDown(10, 0, 0));
  assert(api.PointerUp(10, 3, 4));
  api.PointerDown(20, 0, 0);
  api.PointerMove(20, 8, 0);
  api.PointerMove(20, 0, 0);
  assert(!api.PointerUp(20, 0, 0));
  api.PointerDown(21, 0, 0);
  api.SetHidden(true, 7000);
  assert(!api.PointerUp(21, 0, 0));
  api.SetHidden(false, 7400);
});
