import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";

async function compareSceneFrames(origin, headers, scene) {
  const assembly = "dotnet/_framework/VillageLife.Client.wasm";
  const response = await fetch(`${origin}/${assembly}`);
  assert.equal(response.status, 200);
  assert.equal(response.headers.get("content-type"), "application/wasm");
  const local = await readFile(new URL(`../src/original_browser/wwwroot/${assembly}`, import.meta.url));
  assert(local.equals(new Uint8Array(await response.arrayBuffer())), "Server and test must load the same managed client.");
  const { startClient } = await import("../src/original_browser/wwwroot/dotnet/client.js");
  const codec = await startClient(), poses = new Map(), actors = new Set();
  for (const entity of scene.entities) {
    for (const image of entity.sprites ?? []) poses.set(image.id, image);
    if (entity.avatar) actors.add(entity.avatar);
  }
  for (const id of actors) {
    const response = await fetch(`${origin}/api/avatar/${id}`, { headers });
    assert.equal(response.status, 200);
    for (const image of (await response.json()).images) poses.set(image.id, image);
  }
  for (const pose of poses.values()) {
    const [frame, original] = await Promise.all(["frame", "sprite"].map(async route => {
      const response = await fetch(`${origin}/api/${route}/${pose.id}`, { headers });
      assert.equal(response.status, 200);
      return response.arrayBuffer();
    }));
    const { rgba, mask } = codec.unpack(frame, pose.w, pose.h);
    assert(Buffer.from(original).equals(rgba), `WASM sprite differs from reference RGBA: ${pose.id}`);
    for (let i = 0; i < rgba.length / 4; i++) {
      if (!!(mask[i >> 3] & (1 << (i & 7))) !== (rgba[i * 4 + 3] >= 32)) {
        assert.fail(`WASM picking mask differs from original alpha: ${pose.id} texel ${i}`);
      }
    }
  }
  assert(poses.size > 0);
  console.log(`PASS: decoded pixels and picking masks for ${poses.size} unique original scene frames matched the reference`);
}

// Sample an opaque, unobscured sprite texel on the actual framebuffer. A
// colorful terrain-only frame is not evidence that object art was drawn.
export async function witnessSprites(origin, key, evaluate) {
  const headers = { Authorization: `Bearer ${key}` };
  const scene = await (await fetch(`${origin}/api/village`, { headers })).json();
  await compareSceneFrames(origin, headers, scene);
  const usedCodec = await evaluate(`(() => {
    const urls = performance.getEntriesByType("resource").map(r => new URL(r.name).pathname);
    return urls.includes("/dotnet/_framework/VillageLife.Client.wasm") && urls.some(p => p.startsWith("/api/frame/"));
  })()`);
  assert(usedCodec, "The browser scene must use the shipped WASM decoder and original sprite planes.");
  const image = scene.inventory.find(row => row.id === "107")?.icon;
  assert(image, "The original saved strawberries should link to a material icon");
  assert.equal((await (await fetch(`${origin}/api/sprite/${image.id}`, { headers })).arrayBuffer()).byteLength,
    image.w * image.h * 4);
  const [cssW, cssH, width, height] = await evaluate(`(() => {
    const c = document.querySelector("#terrain");
    return [c.clientWidth, c.clientHeight, c.width, c.height];
  })()`);
  const scale = Math.min(1, Math.max(.22, cssW / 2900));
  const rx = width / cssW, ry = height / cssH;
  const shapes = scene.entities.filter(entity => entity.sprites?.length)
    .sort((a, b) => a.y - b.y).flatMap(entity => entity.sprites.map(pose => ({
      ...pose, left: (entity.x + pose.x - scene.camera.x) * scale + cssW / 2,
      top: (entity.y + pose.y - scene.camera.y) * scale + cssH / 2,
    })));
  const near = shapes.filter(s => s.left < cssW && s.top < cssH &&
    s.left + s.w * scale > 0 && s.top + s.h * scale > 0);
  const samples = [], frames = new Map();
  for (let i = near.length - 1; i >= 0 && samples.length < 6; i--) {
    const s = near[i];
    if (s.w * scale < 8 || s.h * scale < 8) continue;
    for (let y = .2; y < .9; y += .12) {
      for (let x = .15; x < .88; x += .13) {
        const px = Math.floor((s.left + s.w * scale * x) * rx);
        const py = Math.floor((s.top + s.h * scale * y) * ry);
        if (px < 0 || py < 0 || px >= width || py >= height) continue;
        const sx = (px + .5) / rx, sy = (py + .5) / ry;
        if (scene.entities.some(obj => obj.avatar &&
          Math.abs(sx - ((obj.x - scene.camera.x) * scale + cssW / 2)) <= 100 * scale &&
          Math.abs(sy - ((obj.y - scene.camera.y) * scale + cssH / 2)) <= 200 * scale)) continue;
        if (near.slice(i + 1).some(l => sx >= l.left && sx <= l.left + l.w * scale &&
          sy >= l.top && sy <= l.top + l.h * scale)) continue;
        if (!frames.has(s.id)) {
          const response = await fetch(`${origin}/api/sprite/${s.id}`, { headers });
          assert.equal(response.status, 200);
          frames.set(s.id, new Uint8Array(await response.arrayBuffer()));
        }
        const rgba = frames.get(s.id);
        assert.equal(rgba.length, s.w * s.h * 4);
        const u = (sx - s.left) / scale - .5, v = (sy - s.top) / scale - .5;
        const dx = u - Math.floor(u), dy = v - Math.floor(v);
        const at = (Math.floor(v) * s.w + Math.floor(u)) * 4;
        const corners = [at, at + 4, at + 4 * s.w, at + 4 * (s.w + 1)];
        if (corners.some(n => rgba[n + 3] !== 255)) continue;
        const weights = [(1 - dx) * (1 - dy), dx * (1 - dy), (1 - dx) * dy, dx * dy];
        const expected = [0, 1, 2].map(c => Math.round(corners.reduce((sum, p, k) => sum + rgba[p + c] * weights[k], 0)));
        samples.push({ xy: [px, height - py - 1], expected });
        break;
      }
      if (samples.length >= 6) break;
    }
  }
  assert(samples.length >= 4, "Not enough visible original sprite texels for the witness");
  const actual = await evaluate(`new Promise(ok => {
    document.querySelector("#center").click();
    requestAnimationFrame(() => {
      const gl = document.querySelector("#terrain").getContext("webgl2");
      ok(${JSON.stringify(samples.map(s => s.xy))}.map(([x,y]) => {
        const pixel = new Uint8Array(4); gl.readPixels(x,y,1,1,gl.RGBA,gl.UNSIGNED_BYTE,pixel); return [...pixel];
      }));
    });
  })`);
  samples.forEach(({ expected }, i) => assert(expected.every((c, n) => Math.abs(c - actual[i][n]) <= 3),
    `Original sprite pixel ${i} differs: expected ${expected}, got ${actual[i]}`));

  assert(scene.river, "Woodland is expected to contain the original river resource");
  const river = new Uint8Array(await (await fetch(`${origin}/api/environment/river`, { headers })).arrayBuffer());
  assert.equal(river.length, 256 * 256 * 4);
  const minima = [255, 255, 255], maxima = [0, 0, 0];
  for (let i = 0; i < river.length; i += 4) for (let c = 0; c < 3; c++) {
    minima[c] = Math.min(minima[c], river[i + c]); maxima[c] = Math.max(maxima[c], river[i + c]);
  }
  const tiles = new Map(), riverSamples = [], ts = scene.terrain.tileSize;
  for (let y = .05; y < .9 && riverSamples.length < 8; y += .046) {
    for (let x = .04; x < .88 && riverSamples.length < 8; x += .04) {
      const px = Math.floor(width * x), py = Math.floor(height * y);
      const sx = (px + .5) / rx, sy = (py + .5) / ry;
      if (near.some(s => sx >= s.left && sx <= s.left + s.w * scale && sy >= s.top && sy <= s.top + s.h * scale)) continue;
      const wx = (sx - cssW / 2) / scale + scene.camera.x, wy = (sy - cssH / 2) / scale + scene.camera.y;
      if (scene.entities.some(obj => obj.avatar && Math.abs(wx - obj.x) < 120 && Math.abs(wy - obj.y) < 180)) continue;
      const col = Math.floor(wx / ts), row = Math.floor(wy / ts);
      if (col < 0 || row < 0 || col >= scene.terrain.columns || row >= scene.terrain.rows) continue;
      const key = `${col}/${row}`;
      if (!tiles.has(key)) {
        const reply = await fetch(`${origin}/api/terrain/${scene.area}/${key}`, { headers });
        assert.equal(reply.status, 200);
        tiles.set(key, new Uint16Array(await reply.arrayBuffer()));
      }
      const tx = Math.floor(wx - col * ts - .5), ty = Math.floor(wy - row * ts - .5);
      if (tx < 0 || ty < 0 || tx + 1 >= ts || ty + 1 >= ts) continue;
      const at = ty * ts + tx;
      if ([0, 1, ts, ts + 1].every(d => !(tiles.get(key)[at + d] & 1))) riverSamples.push([px, height - py - 1]);
    }
  }
  assert(riverSamples.length >= 3, "Did not find an unobscured, transparent original river channel");
  const waterPixels = await evaluate(`new Promise(ok => {
    document.querySelector("#center").click();
    requestAnimationFrame(() => { const gl=document.querySelector("#terrain").getContext("webgl2");
      ok(${JSON.stringify(riverSamples)}.map(([x,y]) => { const p=new Uint8Array(4);
        gl.readPixels(x,y,1,1,gl.RGBA,gl.UNSIGNED_BYTE,p); return [...p]; })); });
  })`);
  assert(waterPixels.every(p => minima.every((lo, c) => p[c] >= lo - 1 && p[c] <= maxima[c] + 1)),
    "Transparent original map pixels were not filled by the original river palette");
  assert(new Set(waterPixels.map(p => p.join())).size > 1, "The original river must not be a flat clear color");

  const actor = scene.entities.find(entity => entity.avatar && entity.canWork);
  assert(actor, "No authored actor clip was offered in this save");
  const clip = await (await fetch(`${origin}/api/avatar/${actor.avatar}`, { headers })).json();
  assert(clip.frames.length > 1 && clip.images.length > 1);
  const around = [Math.max(0, Math.floor(((actor.x - scene.camera.x - 55) * scale + cssW / 2) * rx)),
    Math.max(0, Math.floor(height - ((actor.y - scene.camera.y + 12) * scale + cssH / 2) * ry)),
    Math.ceil(115 * scale * rx), Math.ceil(160 * scale * ry)];
  const hashes = await evaluate(`(async () => {
    const [x,y,w,h] = ${JSON.stringify(around)};
    const result = [];
    for (let i=0; i<5; i++) {
      await new Promise(resolve => setTimeout(resolve, 120));
      result.push(await new Promise(resolve => {
        document.querySelector("#center").click();
        requestAnimationFrame(() => {
          const gl=document.querySelector("#terrain").getContext("webgl2"), bytes=new Uint8Array(w*h*4);
          gl.readPixels(x,y,w,h,gl.RGBA,gl.UNSIGNED_BYTE,bytes);
          let sum=2166136261;
          for (const byte of bytes) sum=Math.imul(sum^byte,16777619);
          resolve(sum);
        });
      }));
    }
    return result;
  })()`);
  assert(new Set(hashes).size > 1, "The villager region of the original scene never animated");
}
