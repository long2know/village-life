# Phase 3: background music and sound effects

Status: **resolved and implemented** (28 November 2026).
Branch: `feature/v041-phase3-audio` (stacked on
`feature/v041-phase2-achievements` until Phase 1/2 merge).
Baseline: `feature/v041-phase2-achievements` at `211ed2f`.

The user-facing guide is `docs/AUDIO_TROUBLESHOOTING.md`. This document records
the investigation, the confirmed cause and what shipped.

## 1. Outcome

The distorted background music was **emulator CPU starvation of the client's
streamed music decode loop**, not a server, asset or save problem. Raising the
bound BlueStacks instance from 2 to 4 vCPUs fixed it, and the user confirmed
the music then sounded fine.

The product response is deliberately small and read-only:

- `audio-status` reports the saved toggles, the area music mapping and the bound
  instance's CPU allocation.
- The launcher's Settings page has a **Game audio** card that shows the
  instance's cores and warns below four.
- Audio defaults are untouched. A saved `musicEnabled=false` is never changed.

## 2. Corrected problem statement

Music is **enabled by default** in the original client. A saved
`"musicEnabled": "false"` is the player's deliberate workaround, not a backend
default.

Phase 3 was therefore a client/emulator playback investigation:

> Continuous background music is distorted; short sound effects are clean.

The client owns every music and effect asset in its local OBB and mixes them
itself. No server response can make audio distorted, and no backend "fix" is
possible here.

## 3. Evidence

### 3.1 The backend cannot affect playback

- The client binary exposes **no audio, music or sound RPC**. A full enumeration
  of `Client*` service names in `libarm/libpdandroid.so` contains zero matches
  for `audio`, `music` or `sound`.
- The only server-visible audio surface is
  `ClientSettingService/SaveGameSetting`, storing two scalar keys,
  `musicEnabled` and `soundEnabled`. The backend stores and returns them
  verbatim and never interprets them.
- Music and effects come from the local OBB through the client's own
  `GSINTFILE`/`GSINTAUDIO` layer. Nothing is streamed from the server.

### 3.2 The OBB audio is intact

Verified directly against the prepared OBB
`main.241.com.playdemic.villagelife.android.obb`:

| Asset | Result |
| --- | --- |
| `files/mp3/lvig1.mp3` | 2367 frames, 64 kbps, 44100 Hz, mono, exact length |
| `files/mp3/lvig2.mp3` | 2945 frames, 64 kbps, 44100 Hz, mono, exact length |
| `files/mp3/lvig3.mp3` | 3680 frames, 64 kbps, 44100 Hz, mono, exact length |
| `files/mp3/lvtheme.mp3` | 1984 frames, 64 kbps, 44100 Hz, mono, exact length |
| `files/mp3/idle_music_loop.mp3` | 1381 frames, 256 kbps, 44100 Hz, mono |
| `files/mp3/questprogress.mp3` | 55 frames, exact length |

Decoded area music peaks at -5.4 / -6.7 / -2.0 dBFS with zero clipped samples.
`lvtheme` (+0.95 dBFS, 18 clipped samples) and `idle_music_loop` (+1.9 dBFS,
104 clipped samples) clip in the source, but they are not the area tracks that
were distorting.

`install_prepared` / `repair_prepared_obb` push the OBB with a size **and**
SHA-256 check, so the transfer is byte-exact and self-verifying.

### 3.3 The packed `.wav` trap

`files/wav/*.wav` in the OBB are **packed SAD blocks**, not RIFF/WAVE. Sample
headers start with `22 56 00 00 ea 2b 00 00 fc ff ...`, matching the client's
`EncodeWavDataToSadBlock` / `DecodeSadBlockToWavData` / `LOADWAVPACKEDBUILD`
routines. Never re-encode, normalise, re-pack or "repair" them as RIFF audio;
doing so corrupts effects.

### 3.4 Confirmed cause: the music stream underruns

The client streams area music through a long, software-decoded `AudioTrack`
(about ten seconds of buffer at 44.1 kHz). Short effects decode and play
immediately. With too few vCPUs the music decode loop cannot keep the stream
fed. Because the buffer is so large, logcat did not print the classic
`Underrun error on block`; the guest instead wrote short or stale PCM, which is
audible as distortion.

`dumpsys media.audio_flinger` on the reporting instance showed:

| Track | Sample rate | Buffer | Underruns |
| --- | --- | --- | --- |
| Background music | 44100 Hz | 22560 frames | **944** |
| Effects / ambience | 22050 Hz | 318976 / 162671 / 19890 frames | 0 |

Only the 44.1 kHz music track underran. After raising the instance from 2 to 4
vCPUs, the guest ran at about 380% idle of 400%, and the underrun counter stayed
at 944 over more than 40 seconds of sampling: the 944 was a stale burst from
loading, not ongoing starvation. The user then confirmed the music sounded
fine.

Logs also showed 163x `createTrack_l(): mismatch ... requested flags
(00000008) and output flags (00000002)` and 159x `AUDIO_OUTPUT_FLAG_FAST denied
by server`. These are expected for BlueStacks' single primary output and are
not the cause.

### 3.5 Ruled out or deprioritised

- **Host sample-rate mismatch.** Music is 44100 Hz mono and the host output
  device runs at 48000 Hz, but the 4-vCPU change fixed the symptom without any
  sample-rate change. Keep it as a fallback only.
- **BlueStacks audio engine / output device.** `bluestacks.conf` exposes no
  audio-engine or sample-rate keys, only `android_sound_while_tapping` and
  `microphone_device`. Any such change is UI-only.
- **A decoder weakness.** Area music is 64 kbps MP3 and `idle_music_loop` is
  256 kbps; the clean result at 4 vCPUs does not point at the decoder.
- **OBB or save corruption.** The assets and transfer are verified intact.

## 4. What shipped

### 4.1 `audio-status` (read-only)

`src/villagelife/protocol/original_client/audio.py`:

- `saved_audio()` reads `musicEnabled`, `soundEnabled` and the current area from
  the save with `mode=ro`, and closes the connection immediately.
- `instance_cpu()` reads the bound instance from `bluestacks-binding.json`,
  matches it against `list_instances()` and calls `audio_cpu_advice()`.
- `area_music()` resolves `area -> scenario -> backgroundMusic -> audio row ->
  asset` from the authored tables.
- `report()` assembles the CLI and launcher payload.

CLI:

```powershell
python -m villagelife audio-status
python -m villagelife audio-status --village-id <id> --game-tables private-assets/game_tables.sqlite
```

The command opens the database read-only and never writes to the save, OBB,
APK, native library or `bluestacks.conf`.

### 4.2 Instance CPU parsing and advice

`src/villagelife/platforms/bluestacks.py`:

- `Instance.cpus` is parsed from `bst.instance.<id>.cpus`. A missing or
  malformed value is reported as unknown and never blocks instance discovery.
- `MIN_AUDIO_CPUS = 4`.
- `audio_cpu_advice()` returns a plain-language fix for allocations below four
  and `None` for adequate or unknown allocations.

### 4.3 Launcher card

`windows/launcher/Dashboard.cs` adds a **Game audio** card to Settings. It
shows the bound instance's CPU cores, warns below four, and explains that the
server stores the game's two switches without changing them. It refreshes when
the Settings page opens and via **Check game audio**. It never enables music.

### 4.4 Documentation

- `docs/AUDIO_TROUBLESHOOTING.md` - user guide and fallback matrix.
- `docs/TICKET_REVIEW_20261121.md` - distorted-audio row updated.
- `docs/RELEASE_0_4_1.md` - release notes no longer describe audio as an open
  server issue.

## 5. Fix instructions

See `docs/AUDIO_TROUBLESHOOTING.md`. In short:

1. Close the game and launcher.
2. BlueStacks **Settings -> Performance -> CPU allocation**.
3. Set **4 cores** (or more) and restart the instance.
4. Launch the game and turn music on.

If four cores is not enough, the fallback order is: reduce renderer load, match
the host sample rate to 44100 Hz and disable audio enhancements, choose the
output device explicitly, compare 64 kbps area music with the 256 kbps loop,
then cross-check on a physical Android device.

## 6. Non-goals (unchanged)

- Changing audio defaults or re-enabling music automatically.
- Adding audio RPCs or fake audio operations.
- Serving, streaming or transcoding audio from the backend.
- Rewriting, re-encoding or repairing OBB audio assets, including packed SAD
  `.wav` files.
- Patching `libpdandroid.so` audio code.
- Modifying BlueStacks instance settings from code. Report and instruct.
- Reopening the pregnancy work.

## 7. Tests and validation

Automated:

- `tests/test_bluestacks_detection.py`: `cpus` parsing (present, missing,
  malformed, out of range) and `audio_cpu_advice` boundaries.
- `tests/test_audio_diagnostics.py`: saved toggles (string and JSON-boolean
  forms), specific-village lookup, missing database/village, byte-for-byte
  read-only assertion, area music mapping, instance CPU advice, explicit
  binding for imported saves, a binding file with a byte-order mark, and the
  combined report.
- Full suite: `python -m unittest discover -s tests` -> **236 tests, OK**.
- Launcher: `dotnet build windows/launcher/VillageLifeLauncher.csproj -c Release`
  -> **0 warnings, 0 errors**.

Manual:

- The reporting instance at 4 vCPUs played music cleanly; the user confirmed.
- `audio-status` was run read-only against the live database and authored
  tables. It resolved Area 1 to `LVIg2` and reported the saved toggles.
- On the review machine the live binding pointed at an instance that BlueStacks
  no longer listed; the diagnostic reported that instead of guessing.

## 8. Delivery status

- Branch: `feature/v041-phase3-audio`, based on
  `feature/v041-phase2-achievements`.
- `main` is untouched.
- Nothing is committed or pushed without explicit approval.
- PR targets the Phase 2 branch while stacked, `main` only after the stack
  merges.
- Version stays `0.4.1`.

## 9. Follow-ups

- Commit the Phase 3 changes when approved.
- Open the stacked PR after approval.
- If a future report shows music still distorting at four or more cores, work
  through the fallback matrix in `docs/AUDIO_TROUBLESHOOTING.md` before
  considering any client or OBB change.
