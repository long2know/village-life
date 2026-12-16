"""Assemble Wasmdroid's public offline runtime, never a user's APK or save."""
import argparse
from hashlib import file_digest, sha256
import json
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from urllib.request import urlopen
from zipfile import ZipFile


MANIFEST = ("https://raw.githubusercontent.com/Aditya1404Sal/wasmdroid/"
            "2e83d866d3a5c948dceed47a72fcf9486005729f/local/release.json")
MANIFEST_SHA256 = "eb36cab5d60f1afe768be5394740f1fe0320299735a21d25e9b781f698dc7585"


def fetch(url, source, output, expected_size, expected_hash, cache=None):
    name = url.rsplit("/", 1)[1]
    output.parent.mkdir(parents=True, exist_ok=True)
    print(f"Verifying {name} ({expected_size:,} bytes)", flush=True)
    if cache is not None:
        cached = cache / expected_hash
        if cached.exists():
            if cached.is_symlink() or not cached.is_file() or cached.stat().st_size != expected_size:
                raise ValueError(f"Invalid cached asset: {name}")
            with cached.open("rb") as stream:
                if file_digest(stream, "sha256").hexdigest() != expected_hash:
                    raise ValueError(f"Cached SHA-256 mismatch: {name}")
            output.hardlink_to(cached)
            return

    digest = sha256()
    with ((source / name).open("rb") if source else urlopen(url, timeout=120)) as stream, output.open("xb") as dest:
        while chunk := stream.read(1024 * 1024):
            if dest.tell() + len(chunk) > expected_size:
                raise ValueError(f"{name} exceeds its declared size")
            digest.update(chunk)
            dest.write(chunk)
        if dest.tell() != expected_size or digest.hexdigest() != expected_hash:
            raise ValueError(f"Size or SHA-256 mismatch: {name}")
    if cache is not None:
        # Publish only verified inputs. The extracted page gets fresh host code at each boot.
        cached.hardlink_to(output)


def configure_page(site):
    # v0.0.1 inlines web/src/android-manifest.ts's DATA_RAW_MAX in the page.
    # The APK plus its unpacked expansion exceeds 1 GiB. Keep a bounded
    # 1536 MiB limit shared by the install warning, save and restore checks.
    bundle = site / "assets/android-DA4Iv_QD.js"
    script = bundle.read_bytes()
    limit = b"po=1024**3,mo=e=>24+e*4104"
    if script.count(limit) != 1:
        raise ValueError("Unexpected Wasmdroid saved-phone format")
    bundle.write_bytes(script.replace(limit, b"po=1536*1024**2,mo=e=>24+e*4104"))

    index = site / "index.html"
    html = index.read_text(encoding="utf-8")
    if html.count("</head>") != 1:
        raise ValueError("Unexpected Wasmdroid page structure")
    for name in ("landscape.css", "landscape.js", "provision.js", "taps.js"):
        copyfile(Path(__file__).with_name(name), site / name)
    index.write_text(html.replace("</head>", '<link rel="stylesheet" href="./landscape.css">\n'
                                  '<script type="module" src="./landscape.js"></script>\n</head>'), encoding="utf-8")


def prepare(output, source=None, *, cache=None):
    if output.exists() or output.is_symlink():
        raise FileExistsError("Choose a new directory for the browser runtime.")
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent, prefix=".android-") as directory:
        stage = Path(directory)
        manifest = stage / "release.json"
        fetch(MANIFEST, source, manifest, 2522, MANIFEST_SHA256, cache)
        release = json.loads(manifest.read_bytes())
        site = stage / "site"

        def obtain(entry, target):
            fetch(release["url"] + entry["name"], source, target, entry["size"], entry["sha256"], cache)

        page = stage / "page.zip"
        obtain(release["page"], page)
        with ZipFile(page) as bundle:
            bundle.extractall(site)
        configure_page(site)
        image = release["image"]
        obtain(image, site / "files" / image["key"])
        for phone in release["phones"]:
            for part in phone["files"]:
                obtain(part, site / part["key"])
        site.rename(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--source", type=Path, help="Local directory with the pinned release.json and release files")
    args = parser.parse_args()
    prepare(args.output, args.source)
