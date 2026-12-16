# Village Life browser projects

Run the commands below from the fork's `browser/` directory. The
three modes have separate saves. Use the first one to play an Android APK.

**To run the community test APK itself**, use [Android in the browser](#android-in-the-browser-experimental)
on port `8782`. The unmodified APK runs inside Android in the browser tab,
including its own local server. No BlueStacks or video streaming is involved.

**For the original game data and revival saves**, use [original-assets browser mode](docs/original-browser.md)
on port `8781`. The .NET 10 WebAssembly client decodes sprites and handles
map input and timing. WebGL2 draws the scene from your locally supplied expansion.
The Revival Server in this checkout runs the game rules. To play, import a save that
already has a village. New profiles stay at the opening checkpoint: this
separate .NET client does not run the Android engine or its tutorial.

## Android in the browser (experimental)

```sh
docker compose -f compose.android.yaml up --no-build --pull always --wait --wait-timeout 1200
```

This pulls `ghcr.io/long2know/village-life:latest`. To build from source
instead, replace `--no-build --pull always` with `--build`.

1. Open **http://127.0.0.1:8782/?landscape=1** in the latest desktop version of Chrome.
   Click **Start** and wait for the wide Android home screen. The landscape
   setting prevents the game's startup activity from repeatedly restarting
   when it requests a screen rotation.
2. Choose **Install APK** and select your local `VillageLife-V1.71-TEST.apk`.
   Acknowledge Android's old-version notice with **OK**. First launch took
   about ten minutes here, including **Optimizing...**, brief black screens
   and the opening movie. Keep the tab visible. Click or tap to play.
3. **Save before closing the tab.** Press **Home**, then the square **Recents**
   button at the bottom right of the phone. Swipe up both **Village Life**
   cards (the game and its translator), then return **Home**. Click
   **Save my phone** and wait for **Saved in this browser**. Home alone can leave game
   textures loaded and cause a GPU save error. If saving fails, keep the tab
   open, close any remaining Village Life cards and retry.
4. To resume, open the same URL in the same browser profile, choose
   **Continue my phone**, then **Apps** and scroll down to **Village Life**. No reinstall
   is needed. This restores the entire virtual phone, not a Revival Server save.

Only install packages you trust. The normal file picker transfers the APK
directly into the guest; there is no upload endpoint. Do not put APKs, phone
exports, game resources or saves in the web root or build context. To change
ports, set `VILLAGELIFE_ANDROID_PORT` before starting Compose. Browser
storage is separate for each origin.

The small image runs NGINX and the host code. On its **first start** it
downloads about 2.14 GB from the [Wasmdroid v0.0.1 local release](https://github.com/Aditya1404Sal/wasmdroid/releases/tag/v0.0.1).
The host checks the pinned manifest and file hashes before using the Wasm
kernel, WebGL2 renderer, Android 17 disk and blank phone snapshots. Subsequent
starts verify and reuse those public files from the `android_runtime` volume
for the same container UID. That cache does not hold your installed apps or
your phone. The default phone needs 2 GiB of guest memory plus browser
overhead, WebGL2, Wasm JSPI, cross-origin isolation
and space for the browser's local cache. No Docker privileges, KVM, Android
SDK or server-side GPU are required.

The guest is **ARM64 only**. The test APK includes an ARM64 translator for
the 32-bit game. The stock build-241 XAPK alone is not equivalent. There is
no internet relay, sharing endpoint or connection to the server on `8781`.
This mode is for offline play, not multiplayer.

In Chrome, a fresh game reached the original tutorial, completed **Shelter**,
saved, resumed at **Gather Water** and completed that task. This is not a
claim that the entire game works.
The host raises the pinned page's saved data-disk limit from 1 GiB to
1.5 GiB to fit the installed game and its unpacked expansion. Leave several
GiB free for browser storage. Larger saves are not portable to the unmodified
upstream page. Keep downloaded phone files private: they contain the
installed apps and their data.

### Optional: install an operator-supplied APK on Start

Each virtual phone runs in **the visitor's tab**, not in the Docker image.
For a private, single-user deployment you can skip the file picker. On Linux,
mount one trusted APK you have permission to use from **outside** the checkout:

```sh
export VILLAGELIFE_APK=/absolute/private/path/to/game.apk
export VILLAGELIFE_ANDROID_UID="$(id -u)" VILLAGELIFE_ANDROID_GID="$(id -g)"
export COMPOSE_FILE=compose.android.yaml:compose.android.private.yaml
docker compose up --no-build --pull always --wait --wait-timeout 1200
docker compose exec -T android cat /tmp/android-host/install-url
```

Open the printed **private link** in Chrome on the Docker host. Click
**Start**. After Android is ready, the page checks the supplied file's SHA-256,
then hands it to Wasmdroid's normal installer, which installs and opens the
app. Android may still show its old-version notice. Save the phone as
described above to avoid reinstalling on each visit.

The link grants read access to that APK until the container restarts. Don't
post it, log it, share the private deployment or expose its port. Its fragment
is removed from the address bar. The regular `?landscape=1` URL never
requests an APK. Neither mode includes the game in any Docker layer.

**Update:** Close the game and translator cards as above and back up the
phone with **Download**. Select a compatible update signed by the same
publisher and run the following in the same shell. No Git commit or image
rebuild is needed.

```sh
export VILLAGELIFE_APK=/absolute/private/path/to/updated-game.apk
docker compose up --no-build --force-recreate --wait --wait-timeout 1200
docker compose exec -T android cat /tmp/android-host/install-url
```

Open the new private link, choose **Continue my phone**, and confirm the
installation. Cancel to keep the existing app. Android checks compatibility;
the host does not uninstall anything or clear app data on failure. Check your
progress before saving over the previous phone. Use `docker compose down`
and `unset COMPOSE_FILE` when finished with the private deployment.

### Build and publish the Android host

```sh
docker build -t village-life-android:local docker/android
docker run --rm --init --read-only --tmpfs /tmp --cap-drop ALL \
  --security-opt no-new-privileges --mount source=village-android-runtime,target=/var/cache/wasmdroid \
  -p 127.0.0.1:8782:8080 village-life-android:local
```

The **Browser Android image** workflow builds and boots the host on browser
pull requests into `dev`. It publishes the tested image as
`ghcr.io/long2know/village-life:latest` when browser or workflow changes
land on `dev`. Pull requests never publish. A Git tag such as `android-v1.0.0`
publishes `ghcr.io/long2know/village-life:1.0.0` without moving `latest`.
Set `VILLAGELIFE_ANDROID_IMAGE` to that full image reference to pin a release.
The workflow never requires game files or browser data.

GHCR packages may start private. Set the **package** visibility to public
in GitHub Packages to allow anonymous pulls; repository visibility alone
doesn't do this.

### Run without Docker

Without Docker, use Python 3.11+ and system NGINX on Linux:

```sh
python3 docker/android/prepare.py /private/path/to/new-android-site
python3 docker/android/serve.py /private/path/to/new-android-site
```

With the site running, `node tests/android-browser.mjs` checks the landscape
guest's display, touch geometry and Android window settings in a new Chrome
profile. Pass `http://127.0.0.1:8782` for the default portrait phone, or an
explicit URL with `?landscape=1` for landscape. An optional second argument
selects a local APK to install and open. This smoke test checks the launcher,
not gameplay, and discards the test phone on exit. For the automatic path,
`node tests/android-browser.mjs --install-link /private/path/to/install-url`
uses a local link file without putting its contents in the command line.
The upstream release page lists the licenses and corresponding sources for the runtime and OS; the
host preserves the page's `licenses.md`. No game is included in this image.

## Willowbank: standalone adaptation

**Willowbank is a playable, clean-room browser adaptation** built with the same
stack as NFL Blitz and Poly Vector Racer: C# simulation in .NET 10 WebAssembly,
direct WebGL2 rendering, and an ASP.NET Core service. Its world, art, names, and
game balance are newly authored; it does not need the APK, OBB, or original
tables. It is not a full recreation of the Android game and does not import
its saves.

Willowbank does not share saves with either of the other modes.

### Play Willowbank

On a Docker Engine 28+ host with BuildKit and Compose:

```sh
docker compose -f compose.play.yaml up --build --wait
```

Open **http://127.0.0.1:8780**. The web image ships the real WASM build; the
separate save-server image stores checkpoints in the `willowbank_checkpoints`
volume. Only the web port is published. Change it with
`VILLAGELIFE_PLAY_PORT`. Stop with `docker compose -f compose.play.yaml down`
to keep the volume.

If you have the prebuilt `willowbank-saves:local` and `willowbank-web:local`
image archives, load both with `docker load -i <archive>` and use
`docker compose -f compose.play.yaml up --no-build --wait`.

Start at the Pine stand: assign Bram, wait for the work to finish, then
collect the timber. Raise a cottage, repair the crossing, plant the garden,
and welcome a child. Food and water are consumed at meals. The garden and
fishing keep the village supplied after the first chapter, and the
household can grow to four. You can cancel unfinished work if there's room
to return its supplies. Drag the map or focus it and use the arrow keys;
click or tap a site to work there.

The game continues without the save service using browser storage. Reopen it
at the same address in the same browser profile to resume. The server copy is
keyed to that profile, not to a login; clearing the site's browser data removes
the key. Keep this Compose setup local. For a portal deployment, the browser
uses relative URLs and can be mounted under a path by a reverse proxy that
strips the path prefix; the **Games hub** link then returns to `/`.

### Run without Docker

With the .NET 10 SDK and `wasm-tools` workload installed:

```sh
dotnet publish src/VillageLife.Browser -c Release
VILLAGELIFE_BUNDLE="$PWD/src/VillageLife.Browser/bin/Release/net10.0/browser-wasm/AppBundle" \
  dotnet run --project src/VillageLife.SaveHost -c Release -- --urls http://127.0.0.1:8780
```

This serves the same browser build and saves under `artifacts/willowbank-saves`
by default. Set `VILLAGELIFE_SAVE_DIRECTORY` to use another location.

### Validation

`dotnet run --project tests/VillageLife.Checks -c Release` checks the simulated
chapter and save boundaries. To witness the published build in headless Chrome:

```sh
dotnet build src/VillageLife.SaveHost -c Release
node tests/willowbank-browser.mjs \
  src/VillageLife.Browser/bin/Release/net10.0/browser-wasm/AppBundle \
  src/VillageLife.SaveHost/bin/Release/net10.0/VillageLife.SaveHost.dll
```

Add `--nginx` on Linux with NGINX installed to exercise the container's site
configuration, or `--portal` to also test the build and saves under a
`/village-life/` reverse-proxy mount.

## Separate Android revival deployment

This packages the fork's Revival Server from `../src` and provides an optional
host for a separate development export. It is independent of Willowbank and does not include Android game files,
original game tables, saves, or signing keys.

### Upstream server

Requires Docker Engine 28+ with BuildKit and Compose v2.17 or newer.

```sh
docker compose up --build --wait
docker compose exec server python -c 'from urllib.request import urlopen; print(urlopen("http://127.0.0.1:8765/health").read().decode())'
```

The server listens on container loopback. The `saves` volume keeps SQLite saves
and migration backups across restarts; `docker compose down` keeps it, while
`docker compose down -v` deletes it. Set `VILLAGELIFE_SOURCE` to an absolute
path to another local server checkout to override the default.

On Linux, to reach the server by HTTP from the host without the web image, use
a separate local run with host networking. The backend still binds to loopback.

```sh
docker compose build server
docker run --rm --init --network host --read-only --tmpfs /tmp --cap-drop ALL \
  --mount type=volume,source=villagelife-local-api,target=/data \
  villagelife-server:0.4.1
```

From another terminal, `curl http://127.0.0.1:8765/health` checks that run.

The default image runs upstream's development API without proprietary inputs.
For original-protocol testing, the same image accepts upstream `serve` flags,
including `--game-tables` and `--transport-key-file`; mount authorized inputs
read-only at runtime. Asset serving also takes `--xapk`, `--obb`, and
`--inventory`. This setup does not prepare the APK, connect BlueStacks, or
publish the original Android endpoints.

### Hosting a separate browser export

Supply an authorized, uncompressed WebAssembly/WebGL export with `index.html`
and its companion files. Mount only the export, not the project source, Android
archives, private data, or credentials. The files must be readable by the
unprivileged web process.

```sh
export VILLAGELIFE_WEB_BUILD=/absolute/path/to/browser-export
docker compose -f compose.yaml -f compose.web.yaml up --build --wait
```

Open `http://127.0.0.1:8080` (override with `VILLAGELIFE_WEB_PORT`).
The web image serves `.wasm` as `application/wasm` and provides the isolation
headers needed by threaded exports. It proxies `/health` and the bearer-token
`/v1/villages` development routes on the same origin. These routes are **not**
the original game's `/web/ClientService` protocol and do not provide a playable
original village. For development, use upstream's `create-account` and
`issue-token` commands with `docker compose exec server python -m villagelife`;
keep tokens out of the static build. Keep this setup local and use both Compose files when
stopping the web stack with `down`.

An Android APK is not a WebAssembly export. Use the Android host on `8782`
to run a compatible APK, not this export server.

To smoke-test with a synthetic export without Docker, run
`python3 tests/smoke_deployment.py ..` on Linux with
NGINX and headless Chrome installed. It checks a rendered WebGL pixel, a
streamed WASM result, and authenticated API calls against a throwaway save.
