"""Original texture beneath the authored Woodland terrain's transparent channels."""
import struct
import zlib

from .sprites import SpriteFormatError, indexed_rgba


RIVER = "files/tex/environment/river.tga"


def river_rgba(assets):
    data = assets._read(RIVER, 512 * 1024)
    if len(data) < 18 or struct.unpack_from("<4I", data) != (256, 256, 0x00100000, 0):
        raise SpriteFormatError("Unsupported original river texture layout.")
    pixels = 256 * 256
    decoder = zlib.decompressobj()
    decoded = decoder.decompress(data[16:], 1024 + pixels * 2 + 1)
    if (len(decoded) != 1024 + pixels * 2 or not decoder.eof or decoder.unconsumed_tail
            or len(decoder.unused_data) > 3 or any(decoder.unused_data)):
        raise SpriteFormatError("Invalid original water texture stream.")
    return indexed_rgba(decoded[:1024], decoded[1024:], pixels)
