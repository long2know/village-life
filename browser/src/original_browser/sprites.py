"""Read named world poses from the local expansion; no images are bundled."""
from dataclasses import dataclass
from functools import lru_cache
import hashlib
import math
import re
import struct
import zlib


_HEADER = struct.Struct("<II")
_SYMBOL = struct.Struct("<BB7Hff6I")
_RECT = struct.Struct("<HHhh")
_NO_ALIAS = 0xFFFF
_MAX_DIRECTORY = 2 * 1024 * 1024
_MAX_PIXELS = 2048 * 2048
_MAX_STREAM = _MAX_PIXELS * 4 + 65536
_LIBRARY = re.compile(r"assets/graphics/(environment/[a-z0-9_/]+)\.swf", re.I)


class SpriteFormatError(ValueError):
    pass


@dataclass(frozen=True)
class Pose:
    width: int
    height: int
    dx: float
    dy: float
    palette_pos: int
    palette_size: int
    stream_pos: int
    stream_size: int


def directory_size(header, member_size):
    if len(header) != _HEADER.size:
        raise SpriteFormatError("Truncated original sprite header.")
    names, count = _HEADER.unpack(header)
    size = names + 4 + 128 * count
    if (not 0 < count <= 4096 or names + 4 < _HEADER.size + count * _SYMBOL.size
            or size > min(member_size, _MAX_DIRECTORY)):
        raise SpriteFormatError("Invalid original sprite directory.")
    return size


def read_directory(data, member_size):
    """Resolve the first frame; leave unsupported pixel formats out of the result."""
    end = directory_size(data[:8], member_size)
    if len(data) != end:
        raise SpriteFormatError("Truncated original sprite directory.")
    names, count = _HEADER.unpack_from(data)
    names += 4
    cursor = _HEADER.size + count * _SYMBOL.size
    frames, labels = [], []
    for i in range(count):
        symbol = _SYMBOL.unpack_from(data, _HEADER.size + i * _SYMBOL.size)
        mode, _, colors, ref, _, ticks, unique, width, height, pivot_x, pivot_y, base = symbol[:12]
        offsets = cursor + 4 * ticks
        rectangles = offsets + 4 * (unique + 1)
        next_cursor = rectangles + _RECT.size * unique
        if not ticks or not unique or next_cursor > names:
            raise SpriteFormatError("Invalid original sprite timeline.")
        first, = struct.unpack_from("<I", data, cursor)
        if first >= unique:
            raise SpriteFormatError("Invalid original sprite frame selection.")
        start, stop = struct.unpack_from("<II", data, offsets + 4 * first)
        w, h, x, y = _RECT.unpack_from(data, rectangles + _RECT.size * first)
        cursor = next_cursor
        label = bytes(data[names + 128 * i:names + 128 * (i + 1)]).partition(b"\0")[0]
        labels.append(label)
        if ref != _NO_ALIAS:
            if ref >= count:
                raise SpriteFormatError("Invalid original sprite alias.")
            frames.append(ref)
            continue
        if (mode, colors) != (0, 0) and not (mode == 2 and 1 <= colors <= 256):
            frames.append(None)
            continue
        if (not w or not h or w * h > _MAX_PIXELS or w > width or h > height
                or not math.isfinite(pivot_x) or not math.isfinite(pivot_y)
                or base < end or start < 4 * colors or stop <= start
                or stop - start > _MAX_STREAM or base + stop > member_size):
            raise SpriteFormatError("Original sprite frame exceeds its bounds.")
        frames.append(Pose(w, h, pivot_x + x, pivot_y + y, base, colors, base + start, stop - start))
    if cursor != names or len(set(labels)) != count:
        raise SpriteFormatError("Original sprite directory is inconsistent.")
    result = {}
    for i, label in enumerate(labels):
        frame = frames[i]
        seen = set()
        while isinstance(frame, int):
            if frame in seen:
                raise SpriteFormatError("Circular original sprite alias.")
            seen.add(frame)
            frame = frames[frame]
        # Keep every ordinal, including unsupported formats: ANX image
        # references are indices into this exact BIN directory.
        result[label] = frame
    return result


def _unpack_planes(pose, palette, packed):
    pixels = pose.width * pose.height
    size = pixels * (2 if pose.palette_size else 4)
    if size > 4 * _MAX_PIXELS or len(palette) != 4 * pose.palette_size or len(packed) != pose.stream_size:
        raise SpriteFormatError("Invalid original sprite payload.")
    decoder = zlib.decompressobj()
    decoded = decoder.decompress(packed, size + 1)
    if (len(decoded) != size or not decoder.eof or decoder.unconsumed_tail
            or len(decoder.unused_data) > 3 or any(decoder.unused_data)):
        raise SpriteFormatError("Original sprite stream failed its length or padding check.")
    return decoded


def decode_frame(pose, palette, packed):
    decoded = _unpack_planes(pose, palette, packed)
    return indexed_rgba(palette, decoded, pose.width * pose.height) if palette else decoded


def indexed_rgba(palette, decoded, pixels):
    if not 0 < pixels <= _MAX_PIXELS or len(decoded) != 2 * pixels or not 1 <= len(palette) // 4 <= 256 or len(palette) % 4:
        raise SpriteFormatError("Invalid original indexed color or alpha plane.")
    indices = decoded[:pixels]
    if len(palette) < 1024 and max(indices) >= len(palette) // 4:
        raise SpriteFormatError("Original sprite uses an undeclared color.")
    rgba = bytearray(pixels * 4)
    for channel in range(3):
        rgba[channel::4] = indices.translate(palette[channel::4].ljust(256, b"\0"))
    rgba[3::4] = decoded[pixels:]
    return bytes(rgba)


class SceneSprites:
    def __init__(self, assets):
        self.assets = assets
        self.registered = {}
        self._directory = lru_cache(maxsize=256)(self._load_directory)
        self.ordinal_frames = lru_cache(maxsize=96)(lambda member: tuple(self._directory(member).values()))

    def _read(self, member, start, size):
        offset, length = self.assets.members[member]
        if start < 0 or size < 0 or start + size > length:
            raise SpriteFormatError("Sprite read exceeds the indexed resource.")
        with self.assets.expansion.open("rb") as stream:
            stream.seek(offset + start)
            data = stream.read(size)
        if len(data) != size:
            raise SpriteFormatError("Original sprite file changed or is truncated.")
        return data

    def _load_directory(self, member):
        length = self.assets.members[member][1]
        size = directory_size(self._read(member, 0, 8), length)
        return read_directory(self._read(member, 0, size), length)

    def named_frame(self, member, names):
        if member not in self.assets.members:
            return None
        poses = self._directory(member)
        return next((poses[key] for key in names if poses.get(key) is not None), None)

    def image(self, member, pose):
        token = hashlib.sha256(f"{member}:{pose.stream_pos}".encode("ascii")).hexdigest()[:32]
        self.registered[token] = (member, pose)
        return {"id": token, "x": pose.dx, "y": pose.dy, "w": pose.width, "h": pose.height}

    def placements(self, kind, template, rotation):
        """Only issue image handles for resources linked by the scene definitions."""
        library = template.get("library") or template.get("assets")
        match = _LIBRARY.fullmatch(library) if isinstance(library, str) else None
        if not match:
            return []
        member = "files/bin/" + match[1].lower().replace("/", "__") + ".bin"
        if member not in self.assets.members:
            return []
        poses = self._directory(member)
        angle = round(rotation) % 360 if type(rotation) in (float, int) and math.isfinite(rotation) else 0
        if kind == "inventory":
            groups = (("icon",),)
        elif kind == "shelter":
            # Use named closed, static layers, not a construction or conception frame.
            groups = ((f"{layer}_{angle}", f"{layer}_0") for layer in ("floor", "background", "foreground", "door"))
        elif kind == "workshop":
            groups = (("workshop",), ("tables",))
        elif kind == "critter":
            groups = ((f"idle_{angle}", "idle_0"),)
        elif kind == "building_task":
            groups = (("active_0pc",),)
        elif kind == "container_type":
            groups = ((f"world_{angle}", "world_0", "normal_0pc"),)
        elif kind in {"burning", "burning_with_oil"}:
            groups = (("burning_0pc_oil", "burning_0pc"),) if kind == "burning_with_oil" else (("burning_0pc",),)
        else:
            groups = ((f"world_{angle}", "world_0", "world"),)
        placements = []
        for choices in groups:
            for name in choices:
                pose = poses.get(name.encode("ascii"))
                if pose is None:
                    continue
                placements.append(self.image(member, pose))
                break
        return placements

    def _parts(self, token):
        member, pose = self.registered[token]
        palette = self._read(member, pose.palette_pos, 4 * pose.palette_size) if pose.palette_size else b""
        packed = self._read(member, pose.stream_pos, pose.stream_size)
        return pose, palette, packed

    def frame(self, token):
        pose, palette, packed = self._parts(token)
        return struct.pack("<H", pose.palette_size) + palette + _unpack_planes(pose, palette, packed)

    def rgba(self, token):
        return decode_frame(*self._parts(token))
