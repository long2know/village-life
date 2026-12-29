# Native client reverse-engineering inventory

The supplied Android package includes a native `libpdandroid.so` with the
game's request wrappers and much of its client-side game logic. Ghidra's
headless analyzer identified it as 32-bit ARM and exported string-to-function
references. The extracted game tables provide authored content and numeric
rules. These are complementary evidence sources: the native routines show
what the client sends and expects; they do not reveal the unavailable server's
implementation by themselves.

## Current inventory

- **117** exact service/operation route strings were identified in the native
  library: **100 `Client...` RPC operations**, two `ClientService` transport
  endpoints (login/process), and 15 user/social platform routes.
- **130** distinct route-to-function pairs map to **129** native functions.
  Of those, **111** pairs are `Script_*_Server` request wrappers (110
  functions); **83** of those have additional request or format strings
  referenced by the wrapper. These strings are useful field clues, not a
  complete JSON schema.
- **37** of the 100 exact client RPC route names currently appear literally in
  the new backend's `original_client` source. The other **63** need an explicit
  compatibility decision (implement, safely ignore, or reject with evidence).
  The two transport endpoints are handled outside RPC dispatch.
- The existing [`ORIGINAL_OPERATION_COVERAGE.md`](ORIGINAL_OPERATION_COVERAGE.md)
  counts operations named in the historical Python modules. Its 101-name
  baseline and this 100-route native RPC baseline are different inventories;
  neither count should be treated as the total game API by itself.
- The native strings are not a complete operation universe: dynamically
  assembled endpoints, library calls, and data-driven behavior can add
  operations or variants. The packaged tables contain 131 tables and 50,601
  rows, so rule discovery must inspect data as well as route strings.
- [`GAME_TABLE_INVENTORY.csv`](GAME_TABLE_INVENTORY.csv) indexes all 131 tables
  by row count and field names, without copying the original table contents.
  Generate it from a local parsed table database with
  `tools/reverse_engineering/build_game_table_inventory.py`.

JADX decompiled the embedded APK's 6,864 DEX classes into 8,529 Java source
files (with three decompilation errors). The app entry point is a thin Android
activity extending Playdemic's `PDMainActivity`; the request and game logic of
interest is primarily in the native library and packaged scenario/table data,
not the small app-specific Java wrapper.

The full per-operation mapping is in
[`NATIVE_CLIENT_OPERATION_INVENTORY.csv`](NATIVE_CLIENT_OPERATION_INVENTORY.csv).
The CSV is generated from local Ghidra exports with
`tools/reverse_engineering/build_native_operation_inventory.py`; private APK,
DEX, native library, and extracted asset files stay outside the repository.

The latest available `missing-requests (10).json` capture adds runtime
evidence: it contains 120 outcome aggregates across 52 RPC names, representing
684 calls. Its value-free, per-operation request/response shapes are in
[`LATEST_CAPTURE_OPERATION_SUMMARY.csv`](LATEST_CAPTURE_OPERATION_SUMMARY.csv).
It has four
still-missing records: `ClientUserBundleService/CreateUserBundle` (501, twice),
`ClientVillager/Consume` (501, twice), `ClientUser/CompleteTutorial` (501),
and `ClientVillagerService/GetVillagerRelations` (501). Those four routes have
dispatch code in the current checkout, so their capture failures indicate
unsupported request/state variants or a capture from an earlier build; the
sanitized diagnostic does not include the values needed to decide which.
Calls to `ClientTaskService/StartBuildingTask` also include 10 HTTP-style 400
outcomes and six 501 outcomes, with only three successes. At least some 400
building failures are labeled `task_material_requirement`. Preserve those as
separate validation and missing-rule work; the request shape alone cannot
identify the cause. `ClientTaskService/HarvestTask` has two 400 outcomes and
two `InstantCompleteTaskCurve` calls are 501. `GetAreaContent` succeeded 20
times with world entities in this capture, which appears to be the post-
tutorial Woodland scene; it does not establish how the tutorial's scenario-1,
area-0 Strawberry entity was loaded.

Three reported 501 operations—`CompleteTutorial`, `CreateUserBundle`, and
`GetVillagerRelations`—have branches in the current source; the captured shapes
do not contain enough request values or save state to explain their failures.
`Consume` is explicitly limited to known food/water/material interactions and
can still reject other consumption categories. Before changing these rules,
confirm the running backend build matches the working tree and preserve the
rejected call's values in a locally protected diagnostic if available.

## What the evidence says about the recent gameplay reports

The authored FTUE table has an explicit Strawberry Bush (`material_source`
ID 7), which produces material type 107 using Gather Strawberries task 14.
Tutorial sequence 142 enables the `Strawberries` entity; sequence 145 targets
it; sequence 150 associates it with the food work area. The tutorial scenario
contains the bush at `(2950, 3550)`, but its packaged `position.areaId` is **0**.
The normal Woodland scenario's authored entities use area ID **1**. Therefore
an area filter that treats the tutorial entity as normal-area content can drop
it. The next live diagnostic should establish whether the game asks the server
for tutorial area content or whether this entity is expected to be loaded
solely from local scenario data; that distinction determines the correct
fix.

Starting adult variants are authored in `villager_starting_variation` (four
Steve and four Jill records with differing names/genetics/equipment), and the
backend's new-tutorial path selects and persists one variant for each. This
means a blonde-only result is evidence to inspect the actual saved
`variationId`/`genetics` and the `GetUserHash` payload on the affected account;
the source data does not prescribe blonde as the only appearance. Random
selection is not re-applied to an existing save.

The `user_level` table has per-level XP thresholds, population caps, and
villager XP capacities. The server should derive each level transition from
that row and return/persist all affected fields together. Native function
references also show explicit `WheelOfFortuneTypeID` and `IsPaid` fields in
level-up calls, so the level-up UI path must be captured alongside the table
rules.

## Suggested implementation order

1. Keep expanding the request/response inventory from the native wrappers and
   correlate it with consented runtime captures. For each call, record the
   request, response keys, state changes, and replay behavior.
2. Reconstruct common rules from tables first: task costs/timers/rewards,
   level progression, wants, buildings, resources, recipes, and authored
   scenes. Treat each table as data, with small domain services enforcing
   invariants.
3. Implement grouped operations as cohesive services (world/buildings,
   villagers/family, task/work, progression/economy, social). Keep unknown
   cases explicit rather than returning fabricated success.
4. Use the old backend as a behavioral reference only where its behavior can
   be checked against the APK, tables, or observed game traffic. Record each
   inference and confidence level; do not copy assumptions as if they were
   original-server facts.
5. Re-run the same save through transitions and reloads after each change.
   Compare game-visible state and diagnostics, especially tutorial completion,
   area content, building placement, level capacity, naming, and character
   editing.

## In-game gem screen (retired store)

The HUD gem **+** button runs `Script_2158_StateSequenceOpenGemScreen`
(`0x3ce2bc`), which calls `Script_0009_SetNextState(0, 319)` and
`SetNextState(2105, 2109)`. State 319 is `Script_0319_StateDialogGemPurchase`
(`0x3192cc`); its transition/build/refresh handlers are
`Script_0318`/`0319`/`0320`, dispatched from the script table at `0x65d388`.

Panels are built from the authored OBB tables (`GemPurchaseSet`,
`GemPurchaseSetItem`, `currency_payment`, `reward_set`), but prices and the
purchase itself come from Google Play through the `GI_APPSTORE_*` wrappers.
Play delisted the game in 2020, so no product records arrive. The original
crash (`SIGSEGV 0xfffffff0`) was the sale-window epoch, not the missing
products: `Script_1925_IAPModelGetGemPurchaseSoftControlIndex` compares
`StartEpoch`/`EndEpoch` with signed ARM branches, so an `EndEpoch` at or above
`2**31` becomes a negative `int32` and the record is filtered out, leaving the
index at `-1`. The revival server clamps gem-sale epochs to signed `int32`
(`GEM_SALE_END_EPOCH = 2147483600`), so the authored screen and its HUD sale
banner now load normally and no native patch is needed for the crash.

Purchases are redirected to the local server instead of Google Play:

- `0x3199e0` (`mov r0, r5`) becomes `add r0, r5, #0x10000` (`0xE2850801`).
  The `0x10000` marker (`GEM_PACK_OFFSET`) tells the server this
  `currency_payment` id is a gem pack, so the same `BuyStoreItem` request can
  be told apart from ordinary store items without a Play receipt.
- `0x3199e4` (`bl Script_2031_PaymentsModelMakePayment`, `0xEB02B18F`) becomes
  `bl Script_2290_ServerBuyStoreItem` (`0xEB030A1F`). The server grants the
  authored `reward_set_item` gem quantity once per request and does not charge
  Play currency.
- `0x319a78` (`movw r1, #410`, `0xE300119A`) becomes `movw r1, #0`
  (`0xE3001000`). The local server fulfils the pack immediately, but the
  original next state is 410 (`Purchase In Progress`), a dialog that only
  closes when a Google Play billing callback arrives. Because no Play payment
  is created, it sat on screen until the user pressed Back. State 0 ends the
  current dialog and returns to the village. Do not point this at 319:
  `Script_0319` re-sends the selected offer every frame while no Play payment
  is pending, which loops purchases and sounds.
- `0x3198c0` (`beq 0x31a194`, `0x0A000233`) becomes `nop` (`0xE1A00000`).
  `Script_0319` calls `GI_APPSTORE_CanMakePayments` and branches to the
  `Tablet_Alert_AppStore` "The Store is not available. Please check device
  settings." alert when it returns zero. A BlueStacks instance with no
  signed-in Play account therefore piles up that alert on every **+** tap
  (and eventually crashes) instead of opening the gem dialog. The call is
  kept (it may initialise billing state); only this failure branch is
  ignored, because the local server fulfils every gem pack. This removes the
  requirement to sign a Play account into each instance.
- `0x43f7a4` (`beq 0x43f970`, `0x0A000071`) becomes `nop` (`0xE1A00000`).
  `Script_3126_IAP_InitPanels` calls `CanMakePayments` during panel
  initialisation and branched to the same alert at `0x43f994`. With no Play
  account that path fired repeatedly while the panel retried. The call is
  kept; only the alert branch is removed.
- `0x3c6118` (`bne 0x3c618c`, `0x1A00001B`) becomes `nop` (`0xE1A00000`).
  `Script_2032_PaymentsModelIsBlocked` returns "blocked" on the first zero
  result but, on later calls, branched to the same alert at `0x3c61ac`.
  Removing that branch stops the alert pile-up; the model can still report
  the store as blocked without blocking local purchases.
- `0x3df75c` (`ble`, `0xDAFFFFBE`) becomes `nop` (`0xE1A00000`). This removes
  `Script_2246_ServerProcessMessages`' 60-second throttle on the type-1
  inventory-refresh message, so the HUD wallet updates on every tap.

### Free-store card cleanup

The server always serves the authored non-payer set (`PayerType = "2"`)
because it is the only `GemPurchaseSet` carrying the `HUDSaleTag` and
`HeaderSubtitleBanner` layout keys. That keeps the top-left HUD sale art and
the "Gem Store" header, but every card price resolves to "Free", so the
authored sale decoration has to be removed:

- The sale `ButtonCopy` template is
  `[z0.7][s&ffff0000x0.075]@REGULAR_PRICE@[/s][z1.0]\n@SALE_PRICE@` (real
  newline). `0x31a3a4` normally points the `@REGULAR_PRICE@` token literal at
  `0x5ace18`. Repoint that literal at a copy of the whole template in the
  code cave (`0x60dc00`): the first replace consumes the entire decorated
  string and substitutes "Free", and the second `@SALE_PRICE@` token no
  longer matches. The `add r2,pc,r2` at `0x31ac04` uses `0x31ac0c` as its PC.
- Rename the card badge keys in place: `SaleTag` -> `SaleTaw` (`0x5adc3c`)
  and `SaleTagCopy` -> `SaleTagCopx` (`0x5adc44`). The lookup misses, which
  is safe because the non-sale set already omits these keys.
- Rename the sale subtitle keys in place: `HeaderSubtitleBanner` ->
  `HeaderSubtitleBanneq` (`0x5adb28`) and `HeaderSubtitleBannerCopy` ->
  `HeaderSubtitleBannerCopx` (`0x5adb40`). This removes "First-time Buyer
  Sale!" without touching `HUDSaleTag` (`0x5ba164`), so the HUD art stays.
- `0x31999c` (`beq 0x31add0`, `0x0A00050B`) becomes `b 0x319958`
  (`0xEAFFFFED`). The `PanelType: 2` "Get Gems / Free!" tile would otherwise
  open `Script_0392_StateDialogOfferWall`, which cannot load and leaves a
  black screen. Branching to the item-loop continue leaves the tile visible
  but inert.

The price text comes from `GI_APPSTORE_GetPriceForID` (`0x226b3c`), a thin
wrapper around `PDNativeMethods.JAVA_GetPriceForID`. With no Play product
record the Java helper answers "error". The wrapper is replaced with a
position-independent stub (`ldr`/`add r0,pc,r0`/`bx lr`) that returns a static
`"Free\0"` string from the cave at `0x60dba8`, reusing the existing literal
slot at `0x226b60`.

The server send is asynchronous (`Script_2290` queues through
`Script_2237_ServerAddCall` and returns immediately), so purchase feedback
must fire at tap time. The gem-pack path already evaluates
`Script_1924_IAPModelGetGemsAmount(r5)` at `0x3199fc`
(`bl 0x3c16b0`, `0xEB029F2B`), which is exactly where the bought amount is
known. That call is redirected to a trampoline in the zero gap at
`0x60d9a8`:

- `0x3199fc` becomes `bl 0x60d9a8` (`0xEB0BCFE9`).
- The cave `0x60d9a8..0x60e000` is mapped executable by extending
  `PT_LOAD[2]` `p_filesz`/`p_memsz` from `0x60d9a8` to `0x60e000`. The next
  load segment starts at virtual `0x60f1e4`, so there is no overlap.
- `Script_1640_GetWorldTransform(0x33e8)` writes a 0x24-byte transform with
  the position at `+0x18/+0x1c/+0x20`. The trampoline calls it twice (both
  source and destination are the persistent gem counter `0x33e8`) and passes
  `SpewAddHud(amount, 0x143, pos1, pos2)`, matching
  `Script_0492_StateDialogSmallAlertGemReward`.
- `SpewAddHud` ABI: `r0` quantity, `r1` material (`0x143` gems),
  `r2`/`r3` pos1 x/y, `[sp]` pos1 z, `[sp+4..0xc]` pos2 xyz. The trampoline
  keeps `sp` 8-byte aligned, preserves `r4`-`r11` and `r5` (the caller reuses
  `r5` after the call), and returns the gem amount in `r0`.
- Sound uses `Script_1558_GetSFXCode(name)` with `"RewardBubblesCreated"` and
  `"CurrencyBuy"` followed by `GI_StartFX`. `GetSFXCode` builds
  `wav/<name>.wav` and returns a runtime SFX slot, so the slot ids (49/173)
  must not be hard-coded. `"CurrencyBuy"` is not present in the shipped
  `.so`, so it is embedded in the trampoline blob.

Experiments recorded here so they are not repeated:

- Stubbing `GI_APPSTORE_CanMakePayments`, `RequestProductData`,
  `RequestProductDataResponce`, `RegisterProductID`,
  `MarketRequestPurchase` and returning a constant string from
  `GetPriceForID` did not change the original crash.
- Returning full gem-sale tables from `ClientData/GetGemSaleData`, and
  switching the renderer, made no difference once the signed epoch was wrong.
- Stubbing the opener at `0x3ce2bc` (`bx lr`) or the banner updater at
  `0x46e0e0` is still available as an opt-in diagnostic
  (`gem_screen_inert=True`) but leaves the banner art unassigned and is not
  applied by default.

## Limits

No server binary or source is present in the supplied package. Client code and
tables can establish client protocol and authored rules, but server-only
validation, hidden event selection, anti-cheat behavior, and live response
variants require runtime observations or independent evidence. The native
operation inventory is a high-coverage starting point, not proof that every
possible request has been enumerated.

