# Original Village Life browser mode

**To play, import a save that already has a village.** A new profile stays at
the first Revival Server checkpoint. You can reopen it without advancing it,
but the browser does not execute the Android tutorial. Opening a profile
created by an older preview does not rewind its progress.

This mode uses the original Woodland terrain and music from your authorized
copy of the game, the extracted authored game tables, and the original save
format. The renderer reads the expansion's terrain, named BIN world frames,
and ANX villager display lists. It draws original scenery, houses, resource
sites and actors with saved equipment in WebGL2. Villagers use authored
idle/work animation clips; browser playback cadence (24 samples/s), facing
selection and some layer choices are presentation approximations, not measured
Android timing or pixel parity. Woodland's transparent terrain pixels show
the expansion's original river texture, not the canvas clear color. The flow
animation is a browser approximation; alignment with the native water mask
has not been verified. Inventory icons come from the original
material libraries. Tap a visible villager or resource to select it; **Map
markers** shows alternate buttons.

### What runs where

`src/VillageLife.Client` builds C# for .NET 11 WebAssembly. The browser
loads it when opening a village, not when displaying a tutorial checkpoint.
On Android, JNI connects Java to native code and EGL sets up a drawing
surface. Neither is a remote service. Here, JavaScript calls the C# module
and WebGL2 provides the drawing surface. This does not run Android machine code.

| Responsibility | Implementation |
| --- | --- |
| Touch and mouse input | Pointer Events feed the C# camera. Drag to pan, pinch to zoom, or scroll to zoom around the cursor. |
| Clocks and app visibility | C# tracks animation time separately from server deadlines. Hiding the tab pauses animation, not work. On return the browser requests the current saved village. |
| Drawing and audio | WebGL2 draws the scene. The browser pauses music when hidden and resumes it only if it was playing. Changing areas releases the old track. |
| Game rules and storage | The Python adapter calls this checkout's Revival Server. The server checks actions and writes SQLite; a countdown reaching zero on the client never awards a harvest. |

The same C# assembly expands sprite palettes and alpha planes into RGBA
textures and hit-test masks for WebGL. It replaces this project's standalone
WAT decoder; it is **not** a translation of the APK's ARM engine.

Renaming, gathering and harvest use the Revival Server (tested with
**v0.5.0**) against the original-format **working copy**. Open **Craft, build,
farm and learn** to search a saved site's authored recipes, see the material
requirements, start work and collect its output. Only stations present in the
active area are listed. The revival backend, not the browser, checks the
worker, site, time, materials and rewards. **Learn a material** uses the
original non-seasonal catalogue and save timers. Starting and finishing are
free; there is no hidden paid skip. Unsupported original rules fail
explicitly. **Household, happiness and quests** reads actual food, water and
shelter wishes. Food requests vary by villager and can include food available
in the area but not yet in storage. **Give 1** is disabled until you have the
requested item. Select a villager whose wish you can fill, serve their food
or drink, collect their happiness, and claim a shrine level when enough XP
has accumulated.
Fire sites show the original fuel requirements and burn time; lighting or
refueling them uses the inventory and the revival's saved fire state.

Select a villager to see family ties from the save. The server allows one
couple per area to have a baby wish at a time. The married parents must share
a shelter, the mother must not be working, and the village must have room.
The 97-hour wait after a birth applies across all areas and includes the
starter twins. When eligible, check family wishes and select either spouse
to try for a baby. Select the mother to welcome newborns after the timer.
The server saves failed attempts, retry and wish timers, and planned
children; the browser doesn't reroll them, accelerate birth, or buy a
pregnancy option.

Click a shelter on the map or open **Shelters and beds** to assign or empty a
saved bed and collect the shelter's happiness when its timer is ready. A
scenery object with no saved beds cannot house a resident.
**Visit, settle and move** lets you visit an unlocked village without moving
anyone. Riverside and Mountain show their saved objects, villagers and work
sites around the local shrine; their ground artwork is not yet mapped.
Returning to Woodland restores its terrain. The revival server saves the last
visited area and enforces sequential unlocks. Moving a selected resident
is a separate action: the server releases the old bed and rejects a transfer
with unfinished work.
Claims never spend gems in place of XP. Saved quests show the target name
or story title. The server checks each claim before granting rewards. This
is not a full client port or a restoration of Playdemic's historical servers.
Willowbank is separate.

## Prepare local inputs and play

Run these commands from `browser/` with Python 3.11+ and this fork's server. Use private
directories outside the repository. Do not copy any game files, player data,
or access keys into Git or a web directory.

```sh
export VILLAGELIFE_SOURCE="$(cd .. && pwd)"
export PYTHONPATH="$PWD/src:$VILLAGELIFE_SOURCE/src"
export VILLAGELIFE_ORIGINAL_ASSETS=/private/path/to/prepared-assets
export VILLAGELIFE_ORIGINAL_STATE=/private/path/to/browser-play-copy

dotnet publish src/VillageLife.Client -c Release
python3 -m original_browser prepare-assets /private/path/to/test.apk "$VILLAGELIFE_ORIGINAL_ASSETS"
python3 -m original_browser import-save /private/path/to/save-backup.sqlite3 "$VILLAGELIFE_ORIGINAL_STATE"
python3 -m original_browser serve --assets "$VILLAGELIFE_ORIGINAL_ASSETS" --state "$VILLAGELIFE_ORIGINAL_STATE"
```

For a local build, use the .NET 11 SDK. No additional workload is required.
Publishing copies the client from `wwwroot` in the publish output to
`src/original_browser/wwwroot/dotnet/`; keep only build output there.
The Docker web image builds the managed client itself, so hosting with
Compose does not require a local .NET installation.

`prepare-assets` accepts the supplied Android test APK, a build-241 XAPK with
its expansion, or the matching OBB directly. A base APK without its expansion
is not sufficient. The command extracts only the expansion and derives tables;
it never runs APK code. Both output directories must be new.

For a current save, close the game and use an exported standalone SQLite
backup (`backup-db`), not a live database or a SQLite file missing its journals.
For a 0.2.6 legacy save, pass the backed-up **`private_state` directory** instead
of a SQLite file. The matched profile and `.tutorial.json` must both exist.
Legacy pairs can include an in-progress tutorial. With Revival v0.5.0, the
browser can select a village from a standalone SQLite backup only if a bound
world already exists. Keep the original backup if you might return to an
older server; v0.5.0's migrated history requires the newer server.
To reopen a browser profile that has no world yet, keep the complete working
directory. When the backup has more than one village, `--village` selects
the SQLite village UUID or the legacy profile's 64-hex filename stem. The
backup is never overwritten. Keep the entire copy private because it still
contains the original private fields.

To start a separate profile instead of importing one, use
`python3 -m original_browser new "$VILLAGELIFE_ORIGINAL_STATE"` with a new
directory. On first launch the Revival Server initializes the profile at
checkpoint `0`. The browser shows the saved checkpoint, not a replacement
tutorial or a prebuilt village. It never submits a checkpoint change or an
area transition at login. Restart with `serve` and the **same working
directory** to reopen that profile.

Open **http://127.0.0.1:8781/** and enter the contents of `browser-key` from the
working copy directory. This is an access credential for the **working copy**,
not an APK dependency: without it another process on the host could read or
edit a private village. The browser exchanges it for an origin-scoped one-hour
ticket. **Keep this tab unlocked** retains only the ticket in tab storage so a
refresh can show updates. **Lock this tab** forgets it on this tab; it does not
revoke other sessions. An open tab notifies you when the preview host restarts;
reload to see the promoted build without losing the saved village. Different
tabs using the key operate on the same save;
that is **not multiplayer**. The upstream community provider uses local NPCs,
not a live player network. **Dating and weddings · local NPCs** uses that
provider: opt in an eligible single adult, find a candidate, send an invitation
and check replies after the original delay. Eligible dating partners can
propose and complete a wedding, moving the saved NPC spouse into the village.
No action contacts an external player. Keep the key private. The service binds to loopback
and does not send game or save files to an external service. No Android game
assets are included in the repository or images.

To keep a standalone backup of browser play, use the revival server's own
`python3 -m villagelife --db "$VILLAGELIFE_ORIGINAL_STATE/worlds.sqlite3" backup-db /private/path/to/new-backup.sqlite3`.
Choose a new private destination; never overwrite the source backup.

## Two-image Docker deployment

Prepare the same directories first. On Linux, run as their non-root owner:

```sh
export VILLAGELIFE_ORIGINAL_UID="$(id -u)" VILLAGELIFE_ORIGINAL_GID="$(id -g)"
docker compose -f compose.original.yaml up --build --wait
```

Set `VILLAGELIFE_ORIGINAL_PORT` to change the published loopback port. The
server mounts the prepared assets read-only and writes only the selected
working copy. The web image contains frontend code only. Do not expose this
private mode through a public game portal.

## Verification

After publishing the client, with Node.js 22+ and Chrome:

```sh
node --test tests/original-*.test.mjs
VL_TEST_ORIGINAL_ASSETS="$VILLAGELIFE_ORIGINAL_ASSETS" \
  python3 -m unittest discover -s tests -p 'test_original_*.py'
python3 tests/run_original_preview_e2e.py --assets "$VILLAGELIFE_ORIGINAL_ASSETS" --startup
python3 tests/run_original_preview_e2e.py --assets "$VILLAGELIFE_ORIGINAL_ASSETS"
python3 tests/run_original_preview_e2e.py --assets "$VILLAGELIFE_ORIGINAL_ASSETS" --travel
python3 tools/measure_original_scene.py --assets "$VILLAGELIFE_ORIGINAL_ASSETS"
python3 tools/compare_original_work.py --assets "$VILLAGELIFE_ORIGINAL_ASSETS"
python3 tools/original_coverage.py --assets "$VILLAGELIFE_ORIGINAL_ASSETS" \
  --inventory "$VILLAGELIFE_SOURCE/docs/NATIVE_CLIENT_OPERATION_INVENTORY.csv"
```

These use throwaway saves. `--startup` starts with
the real `new` command, opens and reloads the profile in Chrome, then restarts
the host with a nonzero test checkpoint. It checks that opening the save does
not advance it. This is a persistence check, **not** a tutorial playthrough.
Omit `--assets` with `--startup` for a synthetic test that needs no APK.
The gameplay tests and measurement tools explicitly seed a disposable
Woodland fixture, separate from normal application startup.
The normal browser test compares every bound Woodland scene frame and hit
mask from the managed decoder against a separate CPU decoder. Chrome checks
zoom around the pointer, sprite pixels, a moving avatar, save reload, and actual
gathering, bed assignment, feeding, shrine XP, paid crafting and timed learning.
`--travel` also checks that returning to a suspended tab picks up a server-side
change without losing the selected villager.
On Linux with NGINX installed, add `--nginx` to any browser test to use the
web image's real site configuration and a separate API-only server without a
Docker daemon. The differential work replay derives cases from the upstream tables and saved
sites, not from the browser menu. It compares accepted starts, debits,
deadlines, harvests and rejection reasons, reporting successful and rejected
cases separately. It tests the adapter against the revival implementation, not
against a running APK. The scene report counts **all** saved entities in
the Woodland fixture, including unmapped types. It measures resource
bindings only. The operation witness separates calls exercised by adapter
tests from calls reached through Chrome, against **117 distinct operations**
in this revision's static native audit. Setup calls, strings merely present
in the repository, and direct fixture setup are not counted. Unobserved does
not mean unimplemented. None of these metrics is a 90% whole-game accuracy
claim. Full-game fidelity would require an independent original-client replay
with matching save, inputs, camera, clock and observed outcomes across
gameplay and presentation.
