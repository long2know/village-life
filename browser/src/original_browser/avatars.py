"""Resolve the saved villager's original layered artwork and authored timelines."""
from functools import lru_cache
import hashlib
import json
import math
import re

from .avatar_format import IDENTITY, Movie, compose
from .sprites import SpriteFormatError


_NAME = re.compile(r"[a-z0-9_]{1,80}")
_TYPE = re.compile(r"assets/graphics/environment/avatar_types/([a-z0-9_]+)\.swf", re.I)


class Avatars:
    def __init__(self, definitions, sprites):
        self.defs = definitions
        self.sprites = sprites
        self.appearances = {}
        self.movie = lru_cache(maxsize=32)(self._movie)
        self.outfit = lru_cache(maxsize=256)(self._outfit)
        self.resolve_clip = lru_cache(maxsize=128)(self._resolve_clip)
        self.render = lru_cache(maxsize=24)(self._render)

    def _movie(self, stem):
        path = f"files/anx/{stem}.anx"
        return Movie(self.sprites.assets._read(path, 8 * 1024 * 1024))

    def _outfit(self, body, items, facing):
        slots = {}
        for ident in items:
            row = self.defs._indexed("equipment").get(ident)
            if not row:
                continue
            suffix, prefix = row["propLibrarySuffix"].lower(), row["partSetLinkagePrefix"].lower()
            if (suffix and not _NAME.fullmatch(suffix)) or (prefix and not _NAME.fullmatch(prefix)):
                continue
            member = f"files/bin/avatar_props__{body}_props{('_' + suffix) if suffix else ''}.bin"
            for binding in self.defs.matching("equipment_part_set_item", "partSet", row["partSet"]):
                tag = "_".join(part for part in (prefix, binding["linkageId"].lower()) if part)
                labels = [f"{tag}_{facing}".encode("ascii"), tag.encode("ascii")]
                pose = self.sprites.named_frame(member, labels)
                if pose:
                    slots[binding["slot"]] = (member, pose)
        return slots

    def _resolve_clip(self, body, template_id, rotation, action):
        choices = [item for item in self.defs.matching("avatar_animation", "villagerType", template_id)
                   if item["action"] == str(action)]
        choices.sort(key=lambda r: (r["linkage"] != "idle1" if action == 0 else False,
                                    r["emotionalState"] != "0", int(r["id"])))
        for row in choices:
            suffix = row.get("assetFile", "").lower()
            if suffix not in {"", "undefined"} and not _NAME.fullmatch(suffix):
                continue
            stem = "avatar_types__" + body + (f"_{suffix}" if suffix not in {"", "undefined"} else "")
            if any(f"files/{ext}/{stem}.{ext}" not in self.sprites.assets.members for ext in ("bin", "anx")):
                continue
            movie = self.movie(stem)
            angles = [int(a) for a in self.defs.item("rotation_set", row["rotationSet"])["set"].split(",")]
            for facing in sorted(angles, key=lambda a: abs((a - rotation + 180) % 360 - 180)):
                name = f"{row['linkage']}_{facing}"
                if name in movie.names:
                    return stem, movie.names.index(name), facing
        return None

    def reference(self, actor, template, rotation, action=0):
        match = _TYPE.fullmatch(template.get("library", ""))
        equipment = actor.get("equipment", "")
        if not match or not isinstance(equipment, str) or len(equipment) > 1024:
            return None
        items = tuple(part.strip() for part in equipment.split(",") if part.strip())
        if len(items) > 64 or any(not item.isascii() or not item.isdecimal() for item in items):
            return None
        body = match[1].lower()
        facing = round(rotation) % 360 if type(rotation) in (float, int) and math.isfinite(rotation) else 0
        clip = self.resolve_clip(body, template["id"], facing, action)
        if clip is None and action:
            clip = self.resolve_clip(body, template["id"], facing, 0)
        if clip is None:
            return None
        stem, index, angle = clip
        appearance = (body, items, stem, index, angle)
        token = hashlib.sha256(json.dumps(appearance, separators=(",", ":")).encode("ascii")).hexdigest()[:32]
        self.appearances[token] = appearance
        return token

    def load(self, token):
        return self.render(*self.appearances[token])

    def _render(self, body, items, stem, root, facing):
        movie = self.movie(stem)
        base = f"files/bin/{stem}.bin"
        shapes = self.sprites.ordinal_frames(base)
        outfit = self.outfit(body, items, facing)
        images, indices, frames = [], {}, []
        source_frames = movie.clip(root)
        if len(source_frames) > 512:
            raise SpriteFormatError("Original actor sequence exceeds the supported timeline length.")

        def flatten(index, tick, matrix, opacity, ancestors, output, budget):
            if index in ancestors or len(ancestors) >= 24:
                raise SpriteFormatError("Circular or excessively nested original animation.")
            sequence = movie.clip(index)
            for part in sequence[tick % len(sequence)]:
                budget[0] -= 1
                if budget[0] < 0:
                    raise SpriteFormatError("Original actor display list exceeds the supported size.")
                transform = compose(matrix, part.transform)
                alpha = opacity * part.opacity / 255
                if alpha == 0:
                    continue
                if part.kind == "clip":
                    flatten(part.index, tick + part.frame, transform, alpha, ancestors + (index,), output, budget)
                    continue
                if part.kind == "prop":
                    if part.index >= len(movie.slots):
                        raise SpriteFormatError("Invalid original equipment slot reference.")
                    binding = outfit.get(movie.slots[part.index])
                    if not binding:
                        continue
                    member, pose = binding
                else:
                    if part.index >= len(shapes):
                        raise SpriteFormatError("Invalid original avatar image reference.")
                    member, pose = base, shapes[part.index]
                    if pose is None:
                        continue
                key = (member, pose)
                if key not in indices:
                    indices[key] = len(images)
                    images.append(self.sprites.image(member, pose))
                output.append([indices[key], *(round(v, 5) for v in transform), round(alpha, 4)])

        budget = [65_536]
        for tick in range(len(source_frames)):
            parts = []
            flatten(root, tick, IDENTITY, 1, (), parts, budget)
            frames.append(parts)
        return {"clip": movie.names[root], "images": images, "frames": frames}
