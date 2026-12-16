"""Read original ANX display lists as data. No Android instructions are executed."""
from dataclasses import dataclass
from functools import lru_cache
import math
import struct

from villagelife.protocol.original_client.source_assets import _unpack_xml

from .sprites import SpriteFormatError


IDENTITY = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


def compose(parent, child):
    a, b, c, d, x, y = parent
    e, f, g, h, u, v = child
    return (a * e + c * f, b * e + d * f, a * g + c * h, b * g + d * h,
            a * u + c * v + x, b * u + d * v + y)


@dataclass(frozen=True)
class Layer:
    kind: str
    index: int
    frame: int
    opacity: int
    transform: tuple


def layer(data):
    if len(data) < 2:
        raise SpriteFormatError("Truncated original avatar layer.")
    reference, = struct.unpack_from("<H", data)
    if reference == 0xffff:
        if len(data) < 34:
            raise SpriteFormatError("Truncated expanded avatar transform.")
        image, prop, clip, alpha, frame, *matrix = struct.unpack_from("<hhhBB6f", data, 2)
        parts = [(kind, index) for kind, index in (("image", image), ("prop", prop), ("clip", clip)) if index >= 0]
        if len(parts) != 1 or not all(math.isfinite(value) for value in matrix):
            raise SpriteFormatError("Invalid expanded avatar layer.")
        return Layer(*parts[0], frame, alpha, tuple(matrix))
    target = reference & 0x7fff
    if target == 0:
        return None
    if target < 256:
        kind, index = "prop", target - 1
    elif target < 1024:
        kind, index = "clip", target - 256
    else:
        kind, index = "image", target - 1024
    if reference & 0x8000:
        return Layer(kind, index, 0, 255, IDENTITY)

    cursor = 2

    def number(length, signed=False):
        nonlocal cursor
        if cursor + length > len(data):
            raise SpriteFormatError("Truncated packed avatar transform.")
        value = int.from_bytes(data[cursor:cursor + length], "little", signed=signed)
        cursor += length
        return value

    flags = number(1)
    x = number(2 if flags & 128 else 1, True) / 4
    y = number(2 if flags & 64 else 1, True) / 4
    child_frame = number(1) if flags & 32 else 0
    if flags & 16:
        a, b, c, d = (number(3, True) / 65536 for _ in range(4))
    else:
        angle = number(1) * math.tau / 256 if flags & 8 else 0
        scale = number(3, True) / 65536 if flags & 4 else 1
        a, b = math.cos(angle) * scale, math.sin(angle) * scale
        c, d = (b, -a) if flags & 2 else (-b, a)
    return Layer(kind, index, child_frame, number(1) if flags & 1 else 255, (a, b, c, d, x, y))


class Movie:
    def __init__(self, data):
        if not 40 <= len(data) <= 8 * 1024 * 1024:
            raise SpriteFormatError("Invalid original animation container size.")
        header_end, _, count, slots, strings_size = struct.unpack_from("<5I", data)
        if not 0 < count <= 4096 or slots > 255:
            raise SpriteFormatError("Invalid original animation clip inventory.")
        names_at = 40 + 8 * count
        body_at = header_end + 4
        if names_at + strings_size > body_at or not names_at <= body_at <= len(data):
            raise SpriteFormatError("Invalid original animation name table.")
        self.offsets = struct.unpack_from(f"<{count + 1}I", data, 36)
        self.sizes = struct.unpack_from(f"<{count}I", data, 40 + 4 * count)
        if (self.offsets[0] != body_at or self.offsets[-1] != len(data)
                or any(a >= b for a, b in zip(self.offsets, self.offsets[1:]))
                or any(not 20 <= size <= 2 * 1024 * 1024 for size in self.sizes)):
            raise SpriteFormatError("Invalid original animation clip spans.")
        names = data[names_at:body_at].split(b"\0")
        if len(names) < count + slots + 1:
            raise SpriteFormatError("Original animation linkage names are missing.")
        try:
            self.names = [name.decode("ascii") for name in names[:count]]
            self.slots = [name.decode("ascii") for name in names[count:count + slots]]
        except UnicodeDecodeError as error:
            raise SpriteFormatError("Unsupported original animation linkage encoding.") from error
        if len(set(self.names)) != count:
            raise SpriteFormatError("Duplicate original animation linkage.")
        self.data = data
        self.clip = lru_cache(maxsize=192)(self._clip)

    def _clip(self, index):
        if not 0 <= index < len(self.names):
            raise SpriteFormatError("Invalid original animation clip index.")
        lo, hi = self.offsets[index:index + 2]
        # ANX clips use the same bounded literal/back-reference coding as the
        # original tables, but store the uncompressed size in the directory.
        data = _unpack_xml(b"SPK1" + struct.pack("<I", self.sizes[index]) + self.data[lo:hi])
        count, = struct.unpack_from("<H", data, 8)
        start = 16 + 4 * count
        if not 0 < count <= 4096 or start >= len(data):
            raise SpriteFormatError("Invalid original animation frame table.")
        offsets = struct.unpack_from(f"<{count}I", data, 16) + (len(data) - start,)
        if offsets[0] != 0 or any(a >= b for a, b in zip(offsets, offsets[1:])):
            raise SpriteFormatError("Invalid original animation frame spans.")
        frames = []
        for lo, hi in zip(offsets, offsets[1:]):
            frame = data[start + lo:start + hi]
            if len(frame) < 4:
                raise SpriteFormatError("Invalid original display list header.")
            layers = frame[0]
            records = 4 + 2 * layers
            if records > len(frame):
                raise SpriteFormatError("Invalid original display list.")
            spans = struct.unpack_from(f"<{layers}H", frame, 4) + (len(frame) - records,)
            if any(a >= b for a, b in zip(spans, spans[1:])):
                raise SpriteFormatError("Invalid original display list layer spans.")
            frames.append(tuple(part for a, b in zip(spans, spans[1:])
                                if (part := layer(frame[records + a:records + b])) is not None))
        return frames
