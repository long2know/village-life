import assert from "node:assert/strict";
import { readFile, writeFile } from "node:fs/promises";
import { until, withChrome } from "./chrome.mjs";
import { witnessSprites } from "./original-pixels.mjs";

const [origin, keyFile, scenario, checkpoint] = process.argv.slice(2);
if (!origin || !keyFile || !/^http:\/\/127\.0\.0\.1:\d+$/.test(origin)) {
  throw new Error("Usage: node tests/original-browser-e2e.mjs http://127.0.0.1:PORT DISPOSABLE_COPY/browser-key");
}
const key = (await readFile(keyFile, "utf8")).trim();
assert.match(key, /^[a-f0-9]{64}$/);

async function playBrowser({ call, run, errors, paths }) {
  const text = id => run(`document.getElementById(${JSON.stringify(id)})?.textContent`);
  async function savedVillage() {
    const reply = await fetch(`${origin}/api/village`, { headers: { Authorization: `Bearer ${key}` } });
    assert.equal(reply.status, 200);
    return reply.json();
  }
  async function unlock() {
    await until(() => run("document.readyState === 'complete' && document.querySelector('#key')?.checkVisibility()"),
      "Unlock form did not open.");
    await run("document.querySelector('#key').focus()");
    await call("Input.insertText", { text: key });
    await run("document.querySelector('#open').requestSubmit()");
    await until(async () => {
      if (scenario === "--startup" && await run("document.querySelector('#tutorial')?.checkVisibility()")) return true;
      if (await run("document.querySelector('#status').dataset.error === 'true'")) throw new Error(await text("status"));
      return run("document.querySelector('#play').checkVisibility()");
    }, "Original play copy did not open.");
  }
  await call("Page.navigate", { url: `${origin}/` });
  try { await unlock(); }
  catch (error) {
    error.message += ` URL: ${await run("location.href")}; title: ${await run("document.title")}; status: ${await text("status") || "none"}.`;
    throw error;
  }
  if (scenario === "--startup") {
    const verifyCheckpoint = async () => {
      assert(await run("document.querySelector('#tutorial')?.checkVisibility() && !document.querySelector('#play').checkVisibility()"),
        "Opening an unfinished save must not silently enter the village.");
      assert.match(await text("tutorial-checkpoint"), new RegExp(`\\b${Number(checkpoint)}\\b`));
      const saved = await savedVillage();
      assert.equal(saved.tutorial.activeSequence, Number(checkpoint));
      assert(!("entities" in saved), "An unfinished save must not expose a fabricated world.");
    };
    await verifyCheckpoint();
    const firstLoad = await run("performance.timeOrigin");
    await call("Page.reload");
    await until(() => run(`performance.timeOrigin !== ${firstLoad} && document.querySelector('#tutorial')?.checkVisibility()`),
      "Tab reload did not restore the tutorial checkpoint.");
    await verifyCheckpoint();
    assert(!paths.some(path => /^\/(?:dotnet\/|api\/(?:action|terrain|sprite|avatar|frame|environment|music|recipes|materials))/.test(path)),
      "Tutorial startup must not initialize post-tutorial content or send gameplay actions.");
    assert(await run("document.querySelector('#lock').checkVisibility()"));
    await run("document.querySelector('#lock').click()");
    await until(() => run("document.querySelector('#open')?.checkVisibility() && !document.querySelector('#tutorial').checkVisibility()"),
      "Lock did not hide the tutorial checkpoint.");
    assert.deepEqual(errors, []);
    console.log(`PASS: checkpoint ${checkpoint} preserved on open, reload and lock; no village auto-start`);
    return;
  }
  assert.match(await text("village-details"), /Working copy of a Revival SQLite save/);
  assert(paths.includes("/dotnet/_framework/VillageLife.Client.wasm") && paths.includes("/dotnet/_framework/dotnet.native.wasm"),
    "The village must run its managed assembly on the .NET WebAssembly runtime.");
  if (scenario === "--travel") {
    const roster = () => run("[...document.querySelector('#villager').options].map(o => o.value).sort()");
    const residents = await roster();
    assert(residents.length > 0);
    const resident = await run("document.querySelector('#villager').value");
    const { targetId } = await call("Target.createTarget", { url: "about:blank" });
    try {
      await until(() => run("document.hidden"), "The game tab did not suspend.");
      const response = await fetch(`${origin}/api/action`, {
        method: "POST", headers: { Authorization: `Bearer ${key}`, "Content-Type": "application/json" },
        body: JSON.stringify({ action: "rename", requestId: crypto.randomUUID(), villager: resident, name: "Resume check" }),
      });
      assert.equal(response.status, 200);
      assert((await response.json()).entities.some(e => e.id === resident && e.name === "Resume check"));
      await call("Page.bringToFront");
      await until(() => run(`!document.hidden && document.querySelector("#villager").selectedOptions[0]?.text === "Resume check"`),
        "Returning to the tab did not read the updated server state.");
    } finally {
      await call("Target.closeTarget", { targetId });
    }
    await run("document.querySelector('#settlement > summary').click()");
    for (const [area, name] of [[2, "Riverside"], [3, "Mountain"], [1, "Woodland"]]) {
      if (area !== 1) {
        await run("document.querySelector('#settlement .unlock').click()");
        await until(() => run(`[...document.querySelector('#move-to').options].some(o => o.value === '${area}')`),
          `The eligible backup could not unlock ${name}.`);
      }
      await run(`document.querySelector('#move-to').value = '${area}'; document.querySelector('#settlement .visit').click()`);
      await until(async () => (await text("village-details")).startsWith(`${name} ·`), `Did not visit ${name}.`);
      await until(async () => {
        const status = await text("terrain-status");
        if (await run("document.querySelector('#terrain-status').dataset.error === 'true'")) throw new Error(status);
        return status === (area === 1 ? "Original terrain loaded" : "Original scene loaded; ground artwork is not mapped for this area.");
      }, `The saved ${name} scene did not render.`);
      assert(await run("document.querySelectorAll('#station option').length > 0"), `No saved work sites in ${name}.`);
      if (area !== 1) {
        const distinct = await run(`new Promise(ok => {
          document.querySelector('#center').click();
          requestAnimationFrame(() => { const gl=document.querySelector('#terrain').getContext('webgl2');
            const w=gl.drawingBufferWidth, h=gl.drawingBufferHeight, rgba=new Uint8Array(w*h*4);
            gl.readPixels(0,0,w,h,gl.RGBA,gl.UNSIGNED_BYTE,rgba); ok(new Set(new Uint32Array(rgba.buffer)).size); });
        })`);
        assert(distinct > 32, `${name} only drew a blank background instead of original objects.`);
      }
      if (area === 3) {
        const beforeReload = await run("performance.timeOrigin");
        await call("Page.reload");
        await until(() => run(`performance.timeOrigin !== ${beforeReload} && document.querySelector('#play')?.checkVisibility()
          && document.querySelector('#village-details').textContent.startsWith('Mountain')`), "Reload lost the last village.");
        await run("document.querySelector('#settlement > summary').click()");
      }
    }
    assert.deepEqual(await roster(), residents, "Visiting must not move any residents.");
    assert.deepEqual(errors, []);
    console.log("PASS: resume with updated server state, visit Riverside and Mountain, reload, and return to the same roster");
    return;
  }
  await until(async () => {
    if (await run("document.querySelector('#terrain-status').dataset.error === 'true'")) throw new Error(await text("terrain-status"));
    return (await text("terrain-status")) === "Original terrain loaded";
  }, "Authenticated Woodland tiles did not load.");
  const viewport = await run(`(() => {
    const frame = document.querySelector('#viewport').getBoundingClientRect();
    const marker = document.querySelector('#markers .marker');
    return { x: frame.x + frame.width * .65, y: frame.y + frame.height / 2,
      anchor: frame.width * .65, left: parseFloat(marker.style.left) };
  })()`);
  await call("Input.dispatchMouseEvent", { type: "mouseWheel", x: viewport.x, y: viewport.y, deltaX: 0, deltaY: -80 });
  const expected = viewport.anchor + (viewport.left - viewport.anchor) * 1.15;
  const markerX = () => run("parseFloat(document.querySelector('#markers .marker').style.left)");
  await until(async () => Math.abs(await markerX() - expected) < .5, "The live map did not zoom around the mouse pointer.");
  await run("document.querySelector('#center').click()");
  await until(async () => Math.abs(await markerX() - viewport.left) < .5, "Saved view did not restore the camera.");
  const colors = await run(`new Promise(ok => {
    document.querySelector('#center').click();
    requestAnimationFrame(() => {
      const canvas = document.getElementById('terrain'), gl = canvas.getContext('webgl2');
      const pixel = new Uint8Array(4), found = [];
      for (const [x, y] of [[.25,.25],[.5,.25],[.75,.25],[.25,.55],[.55,.55],[.75,.75]]) {
        gl.readPixels(Math.floor(canvas.width*x), Math.floor(canvas.height*y), 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, pixel);
        found.push(pixel.join(','));
      }
      ok(found);
    });
  })`);
  assert(new Set(colors).size >= 3, "The original textures did not paint the WebGL framebuffer.");
  await witnessSprites(origin, key, run);
  if (process.env.VL_E2E_FRAME) {
    const frame = await call("Page.captureScreenshot", { format: "png" });
    await writeFile(process.env.VL_E2E_FRAME, Buffer.from(frame.data, "base64"), { flag: "wx", mode: 0o600 });
  }
  assert(await run("[...document.querySelector('#source').options].some(o => o.text === 'Strawberry Bush')"));
  const edited = "Browser copy check";
  await run("document.querySelector('#name').focus()");
  await call("Input.insertText", { text: edited });
  await run("document.querySelector('#rename').requestSubmit()");
  await until(async () => (await text("status")) === "Villager renamed.", "Original rename was not acknowledged.");
  await run("document.querySelector('#housing > summary').click(); document.querySelector('#housing .beds button').click()");
  await until(async () => (await text("status")) === "Resident assigned to the bed.", "A saved shelter bed could not be assigned.");
  assert(await run(`(() => {
    const value = sessionStorage.getItem('vl-private-tab:' + new URL('.', location.href).pathname);
    return !!value && /^vl1\\./.test(value);
  })()`), "The tab should retain a ticket, not the long-lived play-copy key.");
  const originalLoad = await run("performance.timeOrigin");
  await call("Page.reload");
  await until(() => run(`performance.timeOrigin !== ${originalLoad} && document.querySelector('#play')?.checkVisibility()`),
    "The tab ticket did not reopen the village after reload.");
  assert(await run(`[...document.querySelector('#villager').options].some(o => o.text === ${JSON.stringify(edited)})`));
  await run("document.querySelector('#housing > summary').click()");
  assert((await run("document.querySelector('#housing .beds li').textContent")).includes(edited), "Reload lost the bed occupant.");
  await run("document.querySelector('#housing .beds button').click()");
  await until(async () => (await text("status")) === "Bed emptied.", "The saved bed was not emptied.");
  assert(!(await run("document.querySelector('#housing .beds li').textContent")).includes(edited));
  const stock = name => run(`(() => {
    const label = ${JSON.stringify(name + ": ")};
    const row = [...document.querySelectorAll('#inventory li')].find(item => item.textContent.startsWith(label));
    return row ? Number(row.textContent.slice(label.length)) : 0;
  })()`);
  const selectVillager = id => run(`(() => {
    const select = document.querySelector('#villager');
    select.value = ${JSON.stringify(id)};
    select.dispatchEvent(new Event('change'));
  })()`);
  const worker = await run("document.querySelector('#villager').value");
  const before = await stock("Strawberries");
  await run(`(() => {
    const source = document.querySelector('#source');
    source.value = [...source.options].find(option => option.text === 'Strawberry Bush').value;
    source.dispatchEvent(new Event('change'));
    document.querySelector('#gather').click();
  })()`);
  await until(async () => (await text("status")) === "Gathering started.", "The original gathering task did not start.");
  assert.equal(await stock("Strawberries"), before, "Starting work must not grant its harvest.");
  await until(() => run("document.querySelector('#work button:enabled')?.textContent === 'Collect'"),
    "Original gathering did not reach its deadline.", 40_000);
  await run("document.querySelector('#work button').click()");
  await until(async () => (await text("status")) === "Original work collected.", "The revival server did not collect the harvest.");
  assert.equal(await stock("Strawberries"), before + 25);
  await run("document.querySelector('#care > summary').click()");
  await run("document.querySelector('#care .check button').click()");
  await until(async () => (await text("status")) === "Wishes updated.", "The revival server did not generate food wishes.");
  const hungry = await savedVillage();
  const wish = hungry.care.wishes.find(w => w.category === "Food" && w.stock >= 1);
  assert(wish, "No villager requested a food in stock.");
  await selectVillager(wish.villager);
  assert.equal(await stock(wish.name), wish.stock);
  assert(await run(`(() => {
    const row = [...document.querySelectorAll('#care .wishes li')]
      .find(li => li.firstChild.textContent === ${JSON.stringify("Food: " + wish.name)});
    const give = row?.querySelector('button:enabled');
    give?.click();
    return Boolean(give);
  })()`), `No enabled Give button for the saved ${wish.name} wish.`);
  await until(async () => (await text("status")) === "Wish fulfilled.", "Serving the villager's saved food wish failed.");
  assert.equal(await stock(wish.name), wish.stock - 1);
  const fed = await savedVillage();
  assert(!fed.care.wishes.some(w => w.id === wish.id), "The served wish is still active.");
  const happiness = fed.entities.find(e => e.id === wish.villager).happiness;
  assert(happiness > hungry.entities.find(e => e.id === wish.villager).happiness, "Feeding did not earn happiness.");
  await run("document.querySelector('#care .collect button').click()");
  await until(async () => (await text("status")) === "Happiness collected at the shrine.", "Happiness was not collected.");
  assert.equal((await savedVillage()).care.shrineXp, fed.care.shrineXp + happiness);
  await selectVillager(worker);
  await run("document.querySelector('#production > summary').click()");
  await until(() => run("document.querySelector('#recipe')?.options.length > 0"), "The original workshop did not list recipes.");
  async function catalog(mode, query, label) {
    await run(`(() => {
      const mode = document.querySelector('#work-mode');
      mode.value = ${JSON.stringify(mode)};
      mode.dispatchEvent(new Event('change'));
      const search = document.querySelector('#recipe-search');
      search.value = ${JSON.stringify(query)};
      search.form.requestSubmit();
    })()`);
    await until(() => run(`document.querySelector('#recipe')?.selectedOptions[0]?.text === ${JSON.stringify(label)}`),
      `No original catalogue entry: ${label}`);
  }
  await catalog("learn", "Mangos", "Mangos");
  await run("document.querySelector('#production-start').click()");
  await until(async () => (await text("status")) === "Original learning started.", "Material learning did not start.");
  await catalog("work", "flint pick", "Craft Flint Pick");
  assert.match(await run("document.querySelector('#production .cost').textContent"), /Flint Shards: 5\/3/);
  await run("document.querySelector('#production-start').click()");
  await until(async () => (await text("status")) === "Original work started.", "Crafting did not start.");
  assert.match(await text("work"), /Craft Flint Pick/);
  await until(() => run("document.querySelector('#work button:enabled')?.textContent === 'Collect'"),
    "Original crafting did not reach its deadline.", 68_000);
  await run("document.querySelector('#work button').click()");
  await until(async () => (await text("status")) === "Original work collected.", "Crafting harvest did not commit.");
  assert.match(await text("inventory"), /Flint Pick: [1-9]/);
  await catalog("learn", "Mangos", "Mangos");
  await until(() => run("document.querySelector('#production-start:enabled')?.textContent === 'Finish learning'"),
    "Original material timer did not finish.", 65_000);
  await run("document.querySelector('#production-start').click()");
  await until(async () => (await text("status")) === "Original material learned.", "Material learning did not finish.");
  const saved = await savedVillage();
  const single = Object.keys(saved.localDating.people).find(id => saved.localDating.people[id].singleAdult);
  assert(single, "Expected a single adult in the disposable original starter save.");
  await selectVillager(single);
  await run(`(() => {
    document.querySelector('#npc-dates > summary').click();
    document.querySelector('#npc-dates .consent button').click();
  })()`);
  await until(async () => (await text("status")) === "This villager can now meet local NPCs.", "NPC opt-in failed.");
  await run("document.querySelector('#npc-dates .consent button:nth-child(2)').click()");
  await until(() => run("document.querySelector('#npc-candidate')?.options.length > 0"), "The local NPC roster is empty.");
  await run("document.querySelector('#npc-dates .invite button').click()");
  await until(async () => (await text("status")) === "Date request sent to the local NPC provider.", "Local date request failed.");
  assert.match(await run("document.querySelector('#npc-dates .offers').textContent"), /Waiting/);
  await run("document.querySelector('#lock').click()");
  await until(() => run("document.querySelector('#open')?.checkVisibility() && !document.querySelector('#play')?.checkVisibility()"),
    "Lock did not close the private view.");
  assert(await run("!sessionStorage.getItem('vl-private-tab:' + new URL('.',location.href).pathname)"));
  assert.deepEqual(errors, []);
  console.log("PASS: WASM/WebGL original scene, private tab reload/lock, saved beds, gathering, care, crafting, learning and a local NPC invitation");
}

await withChrome(playBrowser, ["--use-angle=swiftshader", "--enable-unsafe-swiftshader"]);
