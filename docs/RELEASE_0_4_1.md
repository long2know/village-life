# Village Life Community Update 0.4.1

This update brings the improvements developed since the last public release,
0.3.6, together with the latest community ticket fixes.

## What's changed

- Improved handling of long-running saves: completed action history is stored
  separately and compressed when appropriate, while active village data stays
  smaller. Routine building, transfer, feeding and travel checks avoid repeatedly
  scanning old completed actions. History and reward replay protection are retained.
- Reduced repeated data loading, definition parsing and diagnostic writes. Added
  action timing information to help investigate delays on affected computers.
- Updated launcher with separate pages for playing, villages, backups, setup and
  diagnostics, clearer progress and recovery actions, and bounded log display.
- More reliable setup and shutdown: verified game/expansion files, cancellation
  handling, protection against competing launchers, and cleanup of owned processes.
- Improved BlueStacks discovery, including custom installation locations.
- Restored the free starter tools' everlasting markers, including Riverside use.
- Fixed the two-bed layout for known Woodland hero homes in new villages as well
  as imported villages, and fixed separate workshops replacing an existing one.
- Improved skill compatibility and recovery from recorded charm/birth data.
  Starter skill restoration uses a stable fallback where the original choices
  were not saved. Existing recorded choices and purchased ranks are preserved.
- Food and shelter wishes now account for the villager's current village area.
- Fixed stale pregnancy state handling and disabled zero-chance rescue reward
  rows that could prevent otherwise supported tasks from completing.
- Added local-server request protections, bounded resource handling, and build
  provenance/checksums. This is not a network-isolation certification.
- Added read-only audio diagnostics and a launcher **Game audio** check.
  Distorted background music on low-CPU BlueStacks instances is addressed by
  allocating at least four vCPUs; the launcher now warns when the bound instance
  has fewer. Sound effects were unaffected.
- Gems can still be added from the launcher without restarting the game: the
  running client is asked to re-read its inventory, so the HUD counter updates
  within a few seconds. In-game gem offers now buy through the local server
  instead of the retired Google Play screen: tapping an offer shows gem bubbles
  at the counter, plays the purchase sounds, and updates the HUD by the offer's
  amount. No Play purchase or receipt is involved. The gem **+** button opens
  this working store again even when the BlueStacks instance has no Google
  Play account signed in. Cards show a single **Free** label with no
  struck-through price, sale badge or "First-time Buyer Sale!" subtitle; the
  bottom-right **Get Gems** tile stays visible but no longer opens the broken
  Offer Wall. Gems can also be added from **Settings -> Gems** in the launcher.

## Updating and keeping your save

1. Close the game and old launcher. Keep a separate copy of your save folder:
   `%LOCALAPPDATA%\VillageLifeRevivalNext`.
2. Run `VillageLife-Community-0.4.1-Setup.exe`, then open the launcher and click
   **Play**. Existing local villages adapt automatically after a full recovery
   backup is created. Follow guided setup if the Android client needs preparing.
3. Use **My Villages** to select an existing village, including after changing
   BlueStacks instances. For an original 0.2.6 backup, use **Import 0.2.6 Save**
   and select the extracted `private_state` folder. Keep the original backup.

The new history format requires this newer server. If returning to an older
launcher, use the pre-migration recovery backup, not the migrated database.
Migration does not automatically shrink the database file on disk; freed space
is reused. Backups are separate. No village reset is required.

## Download and known limits

The setup EXE includes the original game XAPK and its OBB expansion, the Windows
launcher, local server and signing tools. BlueStacks with a Pie 64-bit instance
is still required; no separate game archive download is needed.

The Windows installer is unsigned. Launcher text is currently English. Some
seasonal/clothing features and reported visual/input stalls remain under
investigation. If background music distorts, give the BlueStacks instance at
least four CPU cores (Settings -> Performance) and restart it; the launcher's
Settings -> Game audio card reports the current allocation. In-game gem offers
are fulfilled by the local server rather than Google Play, so no Play purchase,
receipt or signed-in Play account is required; gems can also be added from
**Settings -> Gems** in the launcher. Server improvements do not guarantee a particular frame rate or speed
multiplier on every computer.

Validation includes 262 automated tests, large-save performance checks, dependency
audits and a packaged-server smoke check. These do not replace testing every
gameplay interaction on every BlueStacks version. If a problem remains, export
the latest session through **Diagnostics** and send the report privately.
