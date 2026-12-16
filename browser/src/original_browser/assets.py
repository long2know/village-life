import re
import shutil
import struct
import zipfile
import zlib

from villagelife.protocol.original_client.source_assets import _expansion_entries, derive_runtime_assets


EXPANSION = "expansion.obb"
TABLES = "game_tables.sqlite"
OBB_NAME = "main.241.com.playdemic.villagelife.android.obb"
MAX_EXPANSION = 512 * 1024 * 1024
TILE_SIZE = 1024
TILE_BYTES = TILE_SIZE * TILE_SIZE * 2
MAPS = {
    1: ("files/tex/expandedmaps/map2", 8, 5),
}
AUDIO = re.compile(r"files/mp3/[a-z0-9_]+\.mp3")


def prepare_assets(source, output):
    expansion = output / EXPANSION
    with expansion.open("xb") as target:
        if source.suffix.lower() == ".obb":
            if not 0 < source.stat().st_size <= MAX_EXPANSION:
                raise ValueError("Original expansion exceeds the supported size.")
            with source.open("rb") as stream:
                shutil.copyfileobj(stream, target, 1024 * 1024)
        else:
            with zipfile.ZipFile(source) as archive:
                matches = [item for item in archive.infolist()
                           if item.filename in {f"assets/vl/{OBB_NAME}",
                                                f"Android/obb/com.playdemic.villagelife.android/{OBB_NAME}"}]
                if len(matches) != 1 or not 0 < matches[0].file_size <= MAX_EXPANSION:
                    raise ValueError("Expected one original expansion in the test APK or XAPK. "
                                     "A base APK alone needs its matching OBB.")
                with archive.open(matches[0]) as stream:
                    shutil.copyfileobj(stream, target, 1024 * 1024)
    if not 0 < expansion.stat().st_size <= MAX_EXPANSION:
        raise ValueError("Original expansion exceeds the supported size.")
    derive_runtime_assets(expansion, output)
    OriginalAssets(output).tile(1, 0, 0)


class OriginalAssets:
    def __init__(self, directory):
        self.expansion = directory / EXPANSION
        self.tables = directory / TABLES
        if not self.tables.is_file():
            raise ValueError("Run prepare-assets before opening an original village.")
        with self.expansion.open("rb") as stream:
            self.members = _expansion_entries(stream, self.expansion.stat().st_size)
        for area, (prefix, cols, rows) in MAPS.items():
            if any(f"{prefix}_{x}{y}.tga" not in self.members for x in range(cols) for y in range(rows)):
                raise ValueError(f"Original area {area} is missing its terrain tiles.")

    def _read(self, member, limit):
        offset, size = self.members[member]
        if not 0 < size <= limit:
            raise ValueError("Original asset exceeds the supported size.")
        with self.expansion.open("rb") as stream:
            stream.seek(offset)
            data = stream.read(size)
        if len(data) != size:
            raise ValueError("Original expansion changed or is truncated.")
        return data

    def tile(self, area, column, row):
        prefix, cols, rows = MAPS[area]
        if not (0 <= column < cols and 0 <= row < rows):
            raise KeyError("Tile not found.")
        packed = self._read(f"{prefix}_{column}{row}.tga", TILE_BYTES + 4096)
        if len(packed) < 18:
            raise ValueError("Truncated original terrain texture.")
        width, height, flags, extra = struct.unpack_from("<4I", packed)
        if (width, height) != (TILE_SIZE, TILE_SIZE) or flags not in {0x00800000, 0x80800000} or extra:
            raise ValueError("Unsupported original terrain texture format.")
        decoder = zlib.decompressobj()
        pixels = decoder.decompress(packed[16:], TILE_BYTES + 1)
        if (len(pixels) != TILE_BYTES or not decoder.eof or decoder.unconsumed_tail
                or len(decoder.unused_data) > 3 or any(decoder.unused_data)):
            raise ValueError("Original terrain texture failed its length or padding check.")
        return pixels

    def music(self, name):
        if not AUDIO.fullmatch(name):
            raise KeyError("Music not found.")
        return self._read(name, 8 * 1024 * 1024)
