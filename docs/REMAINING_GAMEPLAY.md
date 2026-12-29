# Current source and remaining restoration work

Community release **0.5.0** includes standalone gameplay parity, the restored
Achievements menu, launcher themes and village management tools, gem-store
polish, and the accumulated save-performance, reliability and community ticket
repairs below. See [release notes](RELEASE_0_5_0.md).

The [21 November ticket review](TICKET_REVIEW_20261121.md) separates duplicate
public-build reports, new repairs, existing source fixes and remaining client or
seasonal gaps. New repairs include starter mastery tools, hero beds, separate
workshops, skill recovery, regional wishes and remaining history-scan costs.

## Standalone parity update (0.5.0)

The PC/emulator server now includes backend gameplay ported from the standalone
mobile APK reference (embedded server), adapted to this repository's schema and
existing PR #16/#17/#20 behavior:

- Family, pregnancy, birth, baby charms, aging, retirement, dating,
  marriage, wedding records and prepared private NPC wedding villages. Birth
  cooldown is **97 hours** per the standalone changelog; pregnancy and baby
  wishes are scoped **per map area**; hero-shelter capacities use the standalone
  mapping (templates `34:4, 35:4, 36:6, 37:4, 38:6, 39:2, 40:6, 41:6`, plus
  `20:4`).
- Clothing shop and equipment, learning/skill training, gacha, regional tasks,
  Mountain gameplay, remote/off-map work, River Rescue, farewell/final-journey
  events, daily spin/wheel and the rebuilt gem packs/sale window.
- Local ads and local NPC chat transport hooks in `http_api.py`: `/local-ads/*`
  (opt-in video folder, default repository-root `ads`, no videos shipped),
  `/local-npc-chat/*` (embedded mode with `transport_key`), embedded Android
  worker/header handling and `/health` `localAds` summary. Startup compaction,
  rolling-reply trimming and `RpcSlots` are wired in the PC serve path.
- Preserved repository behavior instead of copying standalone forks: original
  achievements, the dynamic gem sale-window response in `ClientData/GetGemSaleData`,
  gem-pack purchase offsets, tutorial twin order and **1000** starting gems,
  existing session transport, and `sessions.portable_mobile` left unset. Only
  `game.dating.local_mobile_catalogue` is enabled by the PC launcher.

### Known gaps after the parity update

- The PC server is offline/single-player by design: external player
  notifications (`ClientDeviceService/Push`, `ClientVillager/CommunityDateReceived`)
  return 501, native Chat transport stays disabled, and the external
  `Chatroom/*`, `Friendship/*`, `FriendshipRequest/*`, `User/*`, `Group/*`,
  `UserMessage/*`, `CharacterRequest/*`, `MaterialRequest/*` and
  `ApplicationSetting/Get` RPCs return 501. Local NPC chat works through the
  local HTTP/RPC paths listed in the coverage inventory.
- The standalone APK's announced winter-season items (winter quest, charms,
  snow map, warm clothing, save import/export UI) are not present in the APK
  reference and remain unimplemented.
- Client-side wiring in the prepared PC client for local ads and local NPC chat
  was not changed; the server endpoints are available for the embedded
  standalone client or future client work.
- Standalone APK host/native/guest runtime source and exact build commit are
  unavailable; only embedded Python modules were used as reference.
- Ticket reports tied to aging, rope crafting, blue eggs and Solstice still
  need targeted verification, and Discord tickets `0060`–`0164` remain
  unavailable except user-pasted excerpts.

## Remaining checks and features

- Continue checking missing-request reports against real gameplay, particularly
  less-common authored quests, area-specific buildings and long-running villages.
- Re-verify ported standalone gameplay against a live original-client session;
  backend fixtures cover rules but not every response variant or native UI flow.
- Expand event/seasonal coverage and original-rule verification. Do not invent
  original event rules or present unimplemented operations as successful.
- Recheck full play sessions on slower PCs and different BlueStacks builds.
  Backend fixture timings measure server work, not rendering frame rates.
- Launcher text is currently English; the original client's language is separate.
- A Windows publisher certificate is not configured. Optional signing support
  exists, but previous installers remain unsigned.
- Guest network isolation is not certified. Diagnostics collect observations and
  do not enforce or establish a complete IPv4/IPv6/DNS/UDP policy.

## Save compatibility in current source

Current-format villages adapt on Play, with a full backup before enabling the
new history format. Completed history is preserved. Schema-2 databases require
the newer code. To return to an older launcher, stop the server and use the
pre-migration recovery copy, rather than the migrated database.
The 0.2.6 importer copies original profile/save files. Keep the original backup
and BlueStacks instance separate until the imported village is checked.

## Validation

The integrated regression run passes **279** tests, including the
standalone-parity fixtures, original transport tests for `/local-ads/*`,
`/local-npc-chat/*` and embedded headers, and PR #9's 29 discovery tests.
Prior private desktop checks cover the new launcher pages, setup/chooser
cancellation, village selection, backups, invalid gem input and error recovery.
Release gating also checks large-save budgets, source privacy/size and pinned
build dependencies. These do not substitute for every gameplay interaction or
clean-PC installer test. See the release manifest for the exact packaged source and validation results.
