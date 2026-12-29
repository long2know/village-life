# Village Life Community Update 0.5.0

This update brings the improvements developed since the last public release,
0.4.1, including standalone gameplay parity, restored Achievements, launcher
themes and village management, gem-store polish, and community-reported fixes.

## What's changed

- Restored the original client's Achievements menu. Progress is reconstructed
  from durable village state, stored per village, and pending gem rewards can
  be claimed once.
- Added a persisted Light/Dark launcher theme and independent village
  management: **Create New Village**, **Delete Village** with a named
  confirmation and portable recovery archive, restore from a recovery archive,
  and tutorial-stage villages shown in **My Villages** and the **Play** picker.
- Added standalone-parity gameplay: family, pregnancy and birth (97-hour
  cooldown and per-area wishes), aging and retirement, dating, marriage and
  weddings, baby charms, clothing shop and equipment, learning and skills,
  gacha, regional tasks, Mountain gameplay, remote/off-map work, River Rescue,
  farewell/final-journey events, the daily spin, and rebuilt gem packs.
- Restored in-game gem purchases through the local server without Google Play:
  tapping an offer grants the authored gem reward and shows gem bubbles, sounds
  and an updated HUD balance. Gem cards show a single **Free** label without a
  struck-through price or sale badge, and the bottom-right **Get Gems** tile no
  longer opens the broken Offer Wall.
- Fixed community dates to use the authored count and genetics, and updated
  worker positions to match the native work-position formula. This avoids the
  date-list overflow and misplaced Riverside workers.
- Completed stories no longer replay when entering a village. `GetQuests` now
  returns native wire records and completed history, fixing the 74 -> 75 -> 77
  Puppy Rescue chain and the Mountain unlock.
- New villages assign the intro twins in the correct order. Consumption-history
  compaction now runs once, and save/backup errors report actionable codes.
- Removed the launcher **Game audio** check card. The read-only
  `audio-status` diagnostic command remains available.
- Added server-side transport hooks for local ads and local NPC chat, including
  embedded worker/header handling, RPC slots and startup compaction. External
  social, chat and community services remain offline in this local release.
- Diagnostics exports now include server and launcher versions, build
  provenance, ADB status and a missing-request summary.

## Updating and keeping your save

1. Close the game and old launcher. Keep a separate copy of your save folder:
   `%LOCALAPPDATA%\VillageLifeRevivalNext`.
2. Run `VillageLife-Community-0.5.0-Setup.exe`, then open the launcher and click
   **Play**. Existing local villages adapt automatically after a full recovery
   backup is created. Follow guided setup if the Android client needs preparing.
3. Use **My Villages** to select an existing village, including after changing
   BlueStacks instances. For an original 0.2.6 backup, use **Import 0.2.6 Save**
   and select the extracted `private_state` folder. Keep the original backup.

Existing villages and achievement progress are preserved; no village reset is
required. The history format requires this newer server. If returning to an
older launcher, use the pre-migration recovery backup rather than the migrated
database. Migration does not automatically shrink the database file on disk;
freed space is reused.

## Download and known limits

The setup EXE includes the original game XAPK and its OBB expansion, the Windows
launcher, local server and signing tools. BlueStacks with a Pie 64-bit instance
is still required; no separate game archive download is needed.

The Windows installer is unsigned. Launcher text is currently English. Some
seasonal/clothing features, external social and community services, and reported
visual/input stalls remain under investigation. Client-side wiring for local ads
and local NPC chat is not included in this release. Server improvements do not
guarantee a particular frame rate or speed multiplier on every computer.

Validation includes 279 automated tests, large-save performance checks,
dependency audits and a packaged-server smoke check. These do not replace
testing every gameplay interaction on every BlueStacks version. If a problem
remains, export the latest session through **Diagnostics** and send the report
privately.
