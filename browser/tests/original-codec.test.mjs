import assert from "node:assert/strict";
import test from "node:test";
import { startClient } from "../src/original_browser/wwwroot/dotnet/client.js";

const codec = await startClient();

test("original indexed frames use plane alpha for color and hit testing, not palette alpha", () => {
  const data = Uint8Array.of(2, 0, 8, 9, 10, 0, 22, 23, 24, 255, 0, 1, 1, 0, 255, 31, 32, 0);
  const image = codec.unpack(data.buffer, 2, 2);
  assert.deepEqual([...image.rgba], [8, 9, 10, 255, 22, 23, 24, 31, 22, 23, 24, 32, 8, 9, 10, 0]);
  assert.deepEqual([...image.mask], [5]);
  const raw = Uint8Array.of(0, 0, 5, 6, 7, 0, 1, 2, 3, 255);
  const second = codec.unpack(raw.buffer, 2, 1);
  assert.deepEqual([...second.rgba], [...raw.slice(2)]);
  assert.deepEqual([...second.mask], [2]);
  assert.deepEqual([...image.mask], [5], "Subsequent uploads must not change earlier picking masks");
  data[10] = 2;
  assert.throws(() => codec.unpack(data.buffer, 2, 2), /undeclared color/);
  assert.throws(() => codec.unpack(data.buffer.slice(0, -1), 2, 2), /planes/);
});

test("managed frame validation rejects oversized inputs and respects a partial final mask byte", () => {
  const data = new Uint8Array(2 + 9 * 4);
  for (const i of [0, 7, 8]) data[2 + i * 4 + 3] = 32;
  assert.deepEqual([...codec.unpack(data.buffer, 3, 3).mask], [129, 1]);
  assert.throws(() => codec.unpack(data.buffer, 3.25, 3), /dimensions/);
  assert.throws(() => codec.api.DecodeFrame(data, 2048, 2049), /dimensions/);
  data[0] = 1;
  data[1] = 1;
  assert.throws(() => codec.unpack(data.buffer, 3, 3), /planes/);
});
