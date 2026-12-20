# Original client operation coverage (code-audit inventory)

This inventory was generated from names referenced by the supplied 2.11 Python modules. It is not a complete capture of all operations that the Android APK might call.
No historical backend modules are included in or executed by this project. Names below are compatibility targets, not copied implementations.

- Legacy operation names in this inventory: **104**.
- Legacy operations with a dispatch path in the new backend: **102**.
- Legacy operations still returning original-call 501: **2** (`ClientDeviceService/Push`, `ClientVillager/CommunityDateReceived`).
- Additional standalone-reference operations with a dispatch path: **32** (see below).
- Total operations with a dispatch path: **134**.
- Additional standalone-reference operations referenced by ported modules but not wired to dispatch (return 501): **35**.
- Original HTTP login/process endpoints exposed: **2**, plus local transport endpoints `/local-ads/*`, `/local-npc-chat/*` and `/health`.

Having a dispatch path does **not** mean the result is gameplay-complete or verified against the real APK. Some optional operations are deliberately empty; some supported operations are tutorial-only or scenario-limited. Counts above come from probing every listed operation with an empty request against a fresh fixture village; a non-501 status means dispatch exists, not that every argument variant succeeds.

## Latest supplied missing-request capture

The supplied `missing-requests (3).json` contains 27 distinct RPC names. All 27 have at least one recorded HTTP-style RPC result code 200, and `records` is empty. `ClientVillagerService/SetName` also has an earlier 501 entry, but later entries for the same operation are 200. This means each operation observed in this capture has a dispatch path; it does not prove every argument variant or gameplay mutation is complete. `object{}` request shapes imported from earlier diagnostics are unknown historical shapes, not proof that the client sent an empty object.

The observed calls are accounted for by `OPTIONAL_EMPTY`, `NORMAL_READ`, the tutorial handler, achievement response, or explicit mutation branches in `original_client/services.py`. This is the current in-capture audit:

- Analytics and optional content: `ClientAnalyticsService/Event`, `Install`, `Tutorial`, `Visit`; `ClientAdvertisement/PuppetShow`; `ClientData/GetBannerData`, `GetEmbedVideoData`, `GetGemSaleData`.
- Achievement: `ClientAchievement/GetUserAchievements`, `GetUnReceievedUserGameAchievements`, `MarkAchievementAsViewed`, `CollectUserGameAchievementReward` (progress reconstructed from durable save state; achievements whose original counters depended on unrecorded event history stay at zero).
- Tutorial/session/settings: `ClientUserHashService/GetUserHash`, `SetActiveSequence`, `SetVillagerName`; `ClientSettingService/GetUserGameSettings`, `SaveGameSetting`; `ClientUserShelterService/ResetHappinessTimer`.
- Startup and world: `ClientStartupService/GetStartupInfo`, `GetAreaContent`; `ClientUserService/ProgressArea`.
- Village reads: `ClientMaterialService/GetUserMaterialTypes`; `ClientQuestService/GetQuests`; `ClientUserBundleService/GetUserBundles`; `ClientUserService/GetUserPayments`, `GetUserNotifications`; `ClientVillagerService/GetUserGachaVillagers`; `ClientWant/AllWants`; `ClientRequestService/GetPaginatedSentRequests`, `GetPaginatedReceivedRequests`.
- Villager mutation: `ClientVillagerService/SetName`.

## Newly dispatched operations

The following **32 legacy operations** were listed as not yet dispatched in the 2.11 audit and now have dispatch paths. Behavior follows the standalone reference build, adapted to this repository's save schema and PR #16/#17/#20 behavior:

- Friends: `ClientFriendService/GetApplicationFriends`, `GetFriendStartupInfo`, `GetFriendStartupInfoForExtras`, `GetFriends`.
- Gacha: `ClientFortune/ConsumeGacha`, `Gacha`.
- Wedding/dating/marriage: `ClientNotification/ProcessAcceptedProposal`, `ClientRelationship/PrepareWedding`, `ClientRequest/AcceptDatingRequest`, `ClientRequestService/DeleteUserRequests`, `SendMarriageRequest`, `ClientUser/TrackMarriageAchievement`.
- Village family/relationships: `ClientUserDecorItemService/DeleteUserDecorItem`, `ClientUtilityService/UpdatePosition`, `ClientVillager/Birth`, `CanConcievePregnancy`, `DesignPregnancy`, `GetCommunityVillagers`, `ReleaseXp`, `SkipRetryConcievePregnancy`, `ClientVillagerService/Breakup`, `CollectVillager`, `CreateGachaVillager`, `GetNeighborVillagers`, `GetPartnerVillager`, `OptIntoCommunity`, `PerformInteractiveActivity`, `SkipPregnancy`, `ClientWant/GenerateChildWants`, `SatisfyRelationshipWant`.
- Messages: `ClientUserService/HandleUserMessages`, `HandleUserNotification`.

The following **32 standalone-reference operations** were not in the legacy inventory and now have dispatch paths:

- Local ads and device registration: `ClientAdvertisement/GetVideoRewardGemAmount`, `ClientDeviceService/SetDeviceInformation`.
- Offline progress and area work: `ClientStartupService/ProcessOfflineConsumption`, `ClientTaskService/StartFishingTask`, `StartHuntingTask`, `StartRegionalTask`; `ClientFarmingService/PlaceFarmPlot`, `ClientFishingService/PlaceFishingBoat`, `ClientHuntingService/PlaceHuntingSled`.
- Economy, shop and clothing: `ClientFortune/GetWOFSpinResult`; `ClientMaterialService/BuyMaterialType`, `SellMaterialType`, `BuyStoreItem`, `BuyClothing`.
- Learning and skills: `ClientMaterialService/StartLearningMaterial`, `SkipLearningMaterial`, `CompleteLearningMaterial`; `ClientVillagerService/BuyVillagerSkill`, `BuySkillsBundle`, `SetVillagerSkill`; `ClientVillagerService/EquipClothingItem`, `UnequipClothingItem`.
- Family and romance reads: `ClientVillager/GetDateableVillagers`, `ClientVillager/RetireVillager`; `ClientVillagerService/GetDateableVillagers`.
- Cleanup: `ClientUserFireService/DeleteUserFire`; `ClientUserMaterialSourceService/DeleteUserMaterialSource`; `ClientUserShelterService/DeleteUserShelter`.
- Local social: `ClientFriendService/GetFriendsAreaContent` (private NPC wedding village only); `LocalOfflineChat/Poll`, `Reset`, `Send`.

These ported paths use the local/prepared-village model of the standalone build: there is no external multiplayer backend, and "community" calls resolve against prepared private NPC village records. Treat each response shape as requiring live-client verification.

## Standalone parity transport and maintenance hooks

- `/local-ads/start`, `/local-ads/video/<token>`, `/local-ads/complete/<token>`: loopback-only, origin/host-checked local ad video session flow backed by the configured `ads` folder (default: repository root `ads`). Video files are opt-in user content and are not shipped. `HEAD` is supported for video probes.
- `/health` reports `localAds` summary (version, folder existence, playable videos, daily cap, active sessions).
- `/local-npc-chat/send`, `poll`, `roster`, `reset`: POST-only JSON endpoints behind the optional `transport_key` and `embedded_android` server mode, loopback-only, for offline NPC chat.
- Embedded Android mode adds worker timeout/503 handling, `Connection: close` on POST responses, and disconnect exception handling. Generated types `RpcSlots`, startup compaction, rolling reply trimming and v7 diagnostics hooks are wired through the PC serve path.
- The PC launcher enables only `game.dating.local_mobile_catalogue`; it does not enable `sessions.portable_mobile` and keeps the repository's FTUE twin order and starting-gem behavior.

## Known incomplete/conditional dispatches

- `ClientBuildingService/CreateUserBuildingTask` (foundation placement only; linked construction tasks are incomplete)
- `ClientBuildingService/DeleteUserBuildingTask`
- `ClientBuildingService/DeleteUserFunBuildingType`
- `ClientUserDecorItemService/CreateUserDecorItem` (single-currency and free placement persist in the area save, with automated replay coverage. The original client's response parsing and dual-price purchase behavior need live verification.)
- `ClientRequestService/GetPaginatedReceivedRequests`
- `ClientRequestService/GetPaginatedSentRequests`
- `ClientStartupService/GetAreaContent`
- `ClientTaskService/HarvestTask`
- `ClientTaskService/InstantCompleteTaskCurve` (authored gem curve; original client timing and all task variants still need regression verification)
- `ClientTaskService/StartBuildingTask` (table-driven construction and upgrade path; response variants need original-client verification)
- `ClientTaskService/StartCraftingTask`
- `ClientTaskService/StartFarmingTask`
- `ClientTaskService/StartGatheringTask`
- `ClientQuestService/AddQuest` (authored target validation; only material and interactive quest completion recovered)
- `ClientQuestService/CompleteQuest` (material and interactive activity objectives only)
- `ClientUser/CompleteTutorial` (local FTUE completion state only)
- `ClientUser/IncreaseLevel` (authored XP thresholds, rewards, population cap, and local wheel prize)
- `ClientWant/GenerateBirthWants`, `GenerateFireWants`, `GenerateFunWants`, `GenerateInteractiveWants`, `GenerateRelationshipWants`, `GenerateRetirementWants`, `GenerateShelterWants` (current wants preserved; event selection deferred)
- `ClientWant/GenerateFoodWants`, `GenerateWaterWants` (authored interval and material mapping; life-stage exceptions are limited)
- `ClientUserBundleService/CreateUserBundle` (commercial offers are recorded as ignored; no offer contents are granted)
- `ClientVillager/Consume` (food and water consumption only; equipment interactions are deferred)
- `ClientVillagerService/PerformFunActivity` (authored eligibility, wear, XP, energy, guaranteed rewards, and persistent weighted reward selection; live-client response variants still need verification)
- `ClientVillagerService/GetVillagerRelations` (local village family history only)
- `ClientVillagerService/GetVillagerSkills` (locally stored skill records only)
- `ClientUserService/UnlockArea`
- `ClientVillagerService/MoveVillagers`
- `ClientUserFireService/StartFire`, `OilFire` (authored fire costs/rewards; live response and timer behavior need client verification)
- `ClientUserShelterService/AssignBedToVillager`, `EmptyBed` (bed state is handled and covered by regression tests; live client verification is still required)
- Shelter bed counts are generated only for templates with a recovered capacity; authored bed arrays are preserved, and unknown templates no longer receive a guessed two-slot layout.
- `ClientUserShelterService/CollectShelterHappiness`, `ResetHappinessTimer` (authored reward/timer rules; live response variants need verification)
- Pregnancy/birth cooldown is **97 hours** per the standalone changelog; pregnancy and baby wishes are scoped **per map area**. Hero-shelter capacity mapping is the standalone target (`34:4, 35:4, 36:6, 37:4, 38:6, 39:2, 40:6, 41:6`, plus `20:4`).
- `ClientUserStory/FinishStory` and `StoryEventStatus` are limited to River Rescue (event 9); other story events return 501.
- `ClientVillagerService/CreateGachaVillagerSet` and `CreateWanderingVillagerSet` are limited to the River Rescue family on the standalone mapping.
- `ClientFriendService/GetFriendsAreaContent` is limited to the prepared private NPC wedding village.

## Not yet dispatched (return original-call 501)

External player notifications are intentionally unavailable:

- `ClientDeviceService/Push`
- `ClientVillager/CommunityDateReceived`

The following operations are referenced by the ported standalone modules or their read/write helpers, but remain unwired on the PC server and return 501. Most are external multiplayer/chat or unused legacy endpoints; do not assume client parity from the standalone reference:

- `ApplicationSetting/Get`
- `CharacterRequest/Create`, `Delete`, `GetReceived`
- `Chatroom/Close`, `Create`, `Get`, `GetByUser`, `GetChatroomUsers`, `Leave`, `Subscribe`, `Unsubscribe`
- `ClientUserStory/FinishStory`, `StoryEventStatus` (non-River-Rescue events)
- `ClientVillagerService/CreateGachaVillagerSet`, `CreateWanderingVillagerSet` (outside River Rescue)
- `ClientWant/Generate`
- `Friendship/GetByUser`, `GetSuggestedFriends`, `Unfriend`
- `FriendshipRequest/Accept`, `Create`, `Decline`, `Delete`, `GetSent`
- `Group/GetTop`
- `LocalOfflineChat/Roster` (the HTTP `/local-npc-chat/roster` route is available in embedded mode)
- `MaterialRequest/GetReceived`
- `User/Get`, `GetByExternalChatUserId`, `GetByExternalChatUserIds`, `GetByUserIds`, `GetTop`, `Search`
- `UserMessage/GetInbox`

## Other routed operations (require client-side regression verification)

- `ClientAchievement/GetUserAchievements`
- `ClientAchievement/GetUnReceievedUserGameAchievements`
- `ClientAchievement/MarkAchievementAsViewed`
- `ClientAchievement/CollectUserGameAchievementReward`
- `ClientBuildingService/GetUserBuildingTasks`
- `ClientAdvertisement/PuppetShow`
- `ClientAdvertisement/SyncVideoWatchedCount`
- `ClientAnalyticsService/Event`
- `ClientAnalyticsService/Install`
- `ClientAnalyticsService/Tutorial`
- `ClientAnalyticsService/Visit`
- `ClientData/GetBannerData`
- `ClientData/GetEmbedVideoData`
- `ClientData/GetGemSaleData`
- `ClientMaterialService/GetUserMaterialTypes`
- `ClientQuestService/GetQuests`
- `ClientSettingService/GetUserGameSettings`
- `ClientSettingService/SaveGameSetting`
- `ClientStartupService/GetStartupInfo`
- `ClientStartupService/GetStartupInfoForExtras`
- `ClientUser/KeepActive`
- `ClientUserBundleService/GetUserBundles`
- `ClientUserHashService/GetUserHash`
- `ClientUserHashService/SetActiveSequence`
- `ClientUserHashService/SetVillagerName`
- `ClientVillagerService/SetName`
- `ClientUserService/GetUserNotifications`
- `ClientUserService/GetUserPayments`
- `ClientUserService/ProgressArea`
- `ClientUserShelterService/ResetHappinessTimer`
- `ClientWant/AllWants`

## Required acceptance evidence

1. Capture consented, redacted original-XAPK startup and gameplay sequences against the **new** server; list each operation and expected response shape.
2. Implement uncovered rules in independent new services; verify persistence, replay protection and cross-account isolation.
3. Exercise building production, tutorial completion, area transitions, family/social interactions, world reload and save migration in an actual VM.
4. Verify a narrowly scoped guest network policy with Wi-Fi enabled before allowing general beta distribution.
