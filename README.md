# Village Life Revival

**Browser builds on this fork's `dev` branch:** [Run Android in Chrome or
build the .NET WebAssembly clients](browser/README.md). The public Docker
image contains the host, not a game package, phone snapshot or save.

This repository contains a **new server implementation** with an original Android-client compatibility layer under `src/villagelife/protocol/original_client/`. It **does not** ship or invoke the old 2.11 backend. Original client materials are read from local, user-supplied files outside Git.

## Play on Windows

The current community release is **0.5.0**, including standalone gameplay
parity, the restored Achievements menu, launcher themes and village management
tools, gem-store polish and community-reported fixes. See
[the release notes](docs/RELEASE_0_5_0.md).

Existing local villages adapt on Play after a full recovery backup. The new
history format requires the newer server: keep the pre-migration backup if
returning to an older version. Migration preserves history and does not
automatically shrink the database file on disk.

**[Download the latest Windows release](https://github.com/matthewanwt/VillageLife-Revival-Server/releases/latest)** · **[Browse all versions](https://github.com/matthewanwt/VillageLife-Revival-Server/releases)**

Open a release and look under **Assets** for the Windows setup EXE. It includes the game archive and expansion, launcher, and local server. Install BlueStacks with a Pie 64-bit instance, then open the launcher and click **Play** for guided setup.

Close the game and launcher before updating. Keep a copy of your save. In the launcher, use **My Villages** to select an existing local village, including after changing BlueStacks instances. For a 0.2.6 backup, use **Import 0.2.6 Save** (under My Villages in the launcher) and choose the extracted `private_state` folder.

Gameplay coverage and known gaps are documented in `docs/ORIGINAL_OPERATION_COVERAGE.md` and `docs/REMAINING_GAMEPLAY.md`.

## Develop and test on Windows

Open PowerShell in your cloned project:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe tools\smoke_new_backend.py
.\.venv\Scripts\python.exe tools\smoke_original_diagnostics.py
```

`smoke_original_diagnostics.py` creates a disposable synthetic original-client
save and exercises compressed/XOR framing, selected RPCs, replay handling,
account isolation, and the privacy-safe diagnostic export. It does not use
BlueStacks, the original APK, private game tables, or an existing save.

For the original-wire smoke test, supply the **locally extracted** original definitions database. Do not add it to Git:

```powershell
.\.venv\Scripts\python.exe tools\smoke_original_client.py --game-tables "C:\VL-Private\game_tables.sqlite"
```

You may add `--legacy-saves "C:\VL-Private\save-backup"` to test a *copy* of old profile/tutorial saves. The source hashes are checked unchanged. This verifies import and request response structure, **not** full gameplay semantics.

## Run the new backend with original-client endpoints

```powershell
.\.venv\Scripts\python.exe -m villagelife --db "$env:LOCALAPPDATA\VillageLifeRevivalNext\worlds.sqlite3" serve --port 80 --game-tables "C:\VL-Private\game_tables.sqlite" --xapk ".\private-assets\VillageLife.xapk" --obb "C:\VL-Private\main.obb" --inventory "C:\VL-Private\obb_tcf.inventory.csv" --transport-key-file "$env:LOCALAPPDATA\VillageLifeRevivalNext\private-client\transport-key.txt"
```

This is for isolated developer analysis only. Prepare the client through the updated launcher first. The original client is patched for the local server at `10.0.2.2:80`, with a private installation capability and separate game resources may be needed. **Running this server does not prove BlueStacks guest isolation** and does not grant permission to distribute the game. Never disable network protection merely to reach the local server.

The private XAPK can live under `private-assets/` (Git-ignored). Run `tools/prepare_original_client.py --help` to inspect local extraction/patch/signing options. It does **not** automatically install the APK or verify network egress restrictions. Keep a stable local signing identity for upgrades.

## BlueStacks detection

The launcher and server locate BlueStacks 5 automatically in this order:

1. **`VILLAGELIFE_BLUESTACKS_HOME`** – checked first if set (highest priority).
2. **Windows registry** – `HKEY_LOCAL_MACHINE\SOFTWARE\BlueStacks_nxt` → `InstallDir` value (also tries `BlueStacks_nxt_cn` and `BlueStacks_msi5` for alternate editions).
3. **`%ProgramFiles%\BlueStacks_nxt`**, **`%ProgramW6432%\BlueStacks_nxt`**, **`%ProgramFiles(x86)%\BlueStacks_nxt`** – standard install locations from environment variables.
4. **`C:\Program Files\BlueStacks_nxt`** – hard-coded last-resort fallback.

A path is accepted only when it contains both `HD-Player.exe` and `HD-Adb.exe`.

If detection fails, the error message lists every path that was searched.
To point the launcher at a custom installation:

```powershell
$env:VILLAGELIFE_BLUESTACKS_HOME = 'D:\BlueStacks5'
```

## Save migration

```powershell
.\.venv\Scripts\python.exe -m villagelife import-legacy "C:\VL-Private\save-backup"
```

This is a read-only dry run. Use `--apply` only on a **backup copy** with a new, separately backed-up database. Existing save payloads and unknown fields are retained as opaque data and are not yet fully translated into verified playable game semantics. See `docs/SAVE_MIGRATION.md`.

## Windows reliability-test installer

`windows/installer/Build-TestInstaller.ps1` builds a private **reliability-test** installer, not a finished game release. At your direction, the handoff bundle includes the supplied XAPK and required game table/inventory data, the new backend, launcher, and Java signing tools. The OBB is extracted from the XAPK on first setup to avoid a duplicate copy. The old 2.11 server is neither included nor a fallback.

First use requires a dedicated BlueStacks Pie64 instance. The launcher warns before replacing an installed original-signed app and keeps saves, prepared files, and the local signing identity in `%LOCALAPPDATA%\VillageLifeRevivalNext`. Guest network isolation has not been certified.

Build the private test installer from PowerShell with Python dependencies, the .NET 11 SDK, Inno Setup 6, and the downloaded JDK:

```powershell
.\windows\installer\Build-TestInstaller.ps1
```

## Repository and preservation

Do not commit APK/XAPK/OBB, extracted artwork, game tables, player saves, device IDs, secrets or logs. Keep original game inputs, signing identities and save recovery copies outside Git. Historical restoration material is retained locally in verified archives; this checkout is the current development source. Use this repository for new code only. Source compatibility testing used locally supplied reference files; those private/proprietary reference bytes are **not in the source release**.

Read `docs/ORIGINAL_CLIENT_PROTOCOL.md`, `docs/ORIGINAL_OPERATION_COVERAGE.md`, and `docs/REMAINING_GAMEPLAY.md` before treating this build as playable.
