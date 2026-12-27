# Audio troubleshooting: distorted background music

Status: **resolved on the reporting instance** (28 November 2026).

## Symptom

- Background music is distorted, crackly or "robotic".
- Short sound effects, UI blips and ambient one-shots sound clean.
- Turning music off in the game's Settings makes everything else sound normal.

This is a client/emulator playback problem. It is **not** a server fault, a bad
download, or a save-data problem.

## Confirmed cause

The original client streams background music through a long, software-decoded
`AudioTrack` (about ten seconds of buffer at 44.1 kHz). Short effects are
decoded and played immediately. When the BlueStacks instance has too few vCPUs,
the music decode loop cannot keep the stream fed. AudioFlinger does not report a
classic "underrun" in logcat because the buffer is so large, but the guest
writes short or stale PCM into it, which is audible as distortion.

The music track is the only stream affected. On the reporting instance:

| Track | Sample rate | Buffer | Underruns |
| --- | --- | --- | --- |
| Background music | 44100 Hz | 22560 frames | **944** |
| Effects / ambience | 22050 Hz | 318976 / 162671 / 19890 frames | 0 |

Raising the instance from **2 to 4 vCPUs** stopped the underruns and the music
then played cleanly. The user confirmed: "Yes it sounds fine."

Supporting evidence:

- `dumpsys media.audio_flinger` showed the underrun counter only on the
  44.1 kHz music track; every 22.05 kHz effect track was at zero.
- The guest was idle (about 380% of 400% idle) after the change, and the
  underrun counter stayed flat over more than 40 seconds of sampling.
- The OBB music assets are intact: `lvig1`, `lvig2`, `lvig3` peak at
  -5.4 / -6.7 / -2.0 dBFS with zero clipped samples. The distortion is not in
  the files.
- The client exposes **no** audio, music or sound RPC. The server only stores
  `musicEnabled` and `soundEnabled` verbatim; it never mixes, streams or
  transcodes audio.
- Logs showed 163x `createTrack_l(): mismatch ... requested flags (00000008)
  and output flags (00000002)` and 159x `AUDIO_OUTPUT_FLAG_FAST denied by
  server`. These are normal for BlueStacks' single primary output and are not
  the cause.

## Fix

1. Close the game and the launcher.
2. In BlueStacks, open **Settings -> Performance -> CPU allocation** for the
   instance used by Village Life.
3. Set **4 CPU cores** (or more) and apply.
4. Restart the instance, then launch the game and turn music on.

Four cores is the minimum. The reporting machine had plenty of headroom at
four; larger villages or heavier renderers may benefit from more.

## What the product does now

Both tools are **read-only**. They never change the save, the OBB, the APK,
the native library or `bluestacks.conf`, and they never re-enable music.

### CLI

```powershell
python -m villagelife audio-status
python -m villagelife audio-status --game-tables private-assets/game_tables.sqlite
```

The report shows:

- the saved `musicEnabled` / `soundEnabled` values and the current area,
- the authored area music mapping (`area -> scenario -> audio -> asset`),
- the bound instance's CPU allocation, with advice when it is below four,
- a reminder that audio is played locally from the OBB.

`--village-id` narrows the save lookup. The command opens the database with
`mode=ro` and closes it immediately.

### Launcher

The launcher no longer has a **Game audio** card on the Settings page. Use the
read-only `audio-status` command to check the bound instance's CPU
allocation; it never offers a "turn music on" button, music is on by default,
and the user's saved choice is left alone.

## If four cores is not enough

Try these in order, restarting the instance after each change:

1. **Reduce renderer load.** Move off software renderer paths and disable
   performance-heavy extras.
2. **Match the host sample rate.** Windows Sound -> output device ->
   Advanced -> set the device to 44100 Hz and disable "Audio enhancements".
   Music is 44100 Hz mono; the host device may be running at 48000 Hz.
3. **Choose the output device explicitly** in BlueStacks Settings -> Sound
   instead of "Default".
4. **Compare bitrates.** Area music is 64 kbps MP3; `idle_music_loop` is
   256 kbps. A bitrate-dependent result points at the decoder rather than the
   scheduler.
5. **Cross-check hardware.** Play the same area on a physical Android device
   with the same prepared client and OBB. Clean audio there means the emulator
   is at fault.

## Things that must not be done

- **Do not re-encode or repack `files/wav/*.wav`.** Despite the extension,
  these are packed SAD blocks, not RIFF/WAVE. Rewriting them as WAV corrupts
  effects audio.
- **Do not change audio defaults or re-enable music automatically.** A saved
  `musicEnabled=false` is the player's deliberate choice.
- **Do not patch the APK, OBB or native audio library** unless a reproducible
  defect proves it necessary. The assets and files checked here are intact.
- **Do not raise the instance's CPU allocation from code.** Report the
  allocation and let the user change it in BlueStacks.

## Related files

- `src/villagelife/protocol/original_client/audio.py` - read-only diagnostics.
- `src/villagelife/platforms/bluestacks.py` - `cpus` parsing, `MIN_AUDIO_CPUS`
  and `audio_cpu_advice`.
- `tests/test_audio_diagnostics.py` - diagnostic and read-only tests.
- `tests/test_bluestacks_detection.py` - CPU parsing and advice tests.
- `docs/PHASE3_AUDIO_PLAN.md` - investigation history and delivery notes.
