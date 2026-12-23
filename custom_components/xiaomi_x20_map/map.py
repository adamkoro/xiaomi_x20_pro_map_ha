"""Decrypt and render a Xiaomi "version 2" JSON cloud map. No Home Assistant imports.

Ported from letitbe-dull/xiaomi-vac (xiaomi_json_decrypt.py, map_vector.py),
which reverse-engineered it from the Xiaomi Home app's robovac plugin.
Works on a real d102gl.
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import math
import unicodedata
import zlib

from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from PIL import Image, ImageDraw, ImageFont

_IV = b"ABCDEF1234123412"


def _aes(key: bytes, data: bytes, encrypt: bool) -> bytes:
    c = Cipher(algorithms.AES(key), modes.CBC(_IV))
    op = c.encryptor() if encrypt else c.decryptor()
    return op.update(data) + op.finalize()


def map_key(model: str, did: str) -> bytes:
    """AES key: md5(AES-CBC(model[-16:], pkcs7(model[-16:] + did)))."""
    model_key = model[-16:].encode("latin1")
    p = padding.PKCS7(128).padder()
    work = p.update(model_key + did.encode("latin1")) + p.finalize()
    return hashlib.md5(_aes(model_key, work, True)).digest()


def decrypt(raw: bytes, model: str, did: str) -> dict:
    """Downloaded blob -> map JSON. Blob is {"version":2,"data":"<b64 AES>"}."""
    env = json.loads(raw)
    if env.get("version") != 2:
        raise ValueError(f"unsupported map blob version {env.get('version')!r}")
    plain = _aes(map_key(model, did), base64.b64decode(env["data"]), False)
    u = padding.PKCS7(128).unpadder()
    return json.loads(_inflate(u.update(plain) + u.finalize(), MAX_JSON_BYTES))


# The map file is untrusted: without limits a tiny one can freeze or fill up all of Home Assistant.
# ponytail: guessed from real homes, with room to spare. Raise one if a real map gets rejected.
MAX_JSON_BYTES = 4 << 20  # parsed, hostile JSON takes 50 times as much memory
MAX_SIDE = 2048  # cells; 100 m at 50 mm/cell
MAX_CELLS = 1 << 20  # after cropping; 2600 m2 at 50 mm/cell
MAX_ITEMS = 100  # furniture, rooms
MAX_PATH = 50_000  # points; the oldest are left out


def _inflate(buf: bytes, limit: int) -> bytes:
    """zlib.decompress capped at `limit` bytes. Too big or truncated -> ValueError."""
    d = zlib.decompressobj()
    out = d.decompress(buf, limit)
    if not d.eof:
        raise ValueError("map data too large or truncated")
    return out


# Cell values: 0 unknown, 1-2 floor, 3-63 room grid id, >63 wall.
_ROOM_COLORS = [(0x6f, 0xa8, 0xdc), (0x93, 0xc4, 0x7d), (0xf6, 0xb2, 0x6b),
                (0xc2, 0x7b, 0xa0), (0xff, 0xd9, 0x66), (0x76, 0xa5, 0xaf)]
_PALETTE = bytearray()
for _v in range(256):
    if _v == 0:
        _c = (0, 0, 0)
    elif _v <= 2:
        _c = (0xcc, 0xcc, 0xcc)
    elif _v <= 63:
        _c = _ROOM_COLORS[_v % len(_ROOM_COLORS)]
    else:
        _c = (0x33, 0x33, 0x33)
    _PALETTE += bytes(_c)


DOCK_COLOR = (0x2e, 0xa0, 0x43)
ROBOT_COLOR = (0x1e, 0x6f, 0xd9)
FURNITURE_COLOR = (0x4e, 0x3b, 0x31, 0xff)
FURNITURE_FILL = (0x8a, 0x6a, 0x55, 0xd0)
PILLOW_COLOR = (0xf3, 0xec, 0xe4, 0xff)
BED = 1110  # furniture "type"
PATH_COLOR = (0xff, 0xff, 0xff, 0xff)  # opaque: alpha shows the card background (grey)
ROBOT_RADIUS_MM = 175  # X20 Pro is ~35 cm across


def _num(v) -> float:
    """A finite number below 1 km in mm; anything else is a ValueError."""
    try:
        n = float(v)
    except (TypeError, OverflowError):
        raise ValueError("not a number") from None
    if not abs(n) < 1e6:  # also true for NaN
        raise ValueError("number out of range")
    return n


def _items(v, limit: int) -> list:
    return v[-limit:] if isinstance(v, list) else []


def pose(p) -> tuple[float, float, int | None] | None:
    """{"x", "y", "yaw"} of the map JSON -> (x_mm, y_mm, heading), or None if unreadable.
    Heading: degrees counter-clockwise from +x. The robot sends milliradians."""
    try:
        x, y = _num(p["x"]), _num(p["y"])
    except (KeyError, TypeError, ValueError):
        return None
    try:
        return x, y, round(math.degrees(_num(p["yaw"]) / 1000)) % 360
    except (KeyError, TypeError, ValueError):
        return x, y, None


def object_name(raw) -> str | None:
    """p10.1 map-obj-name: "<uid>/<did>/0", or while cleaning
    {"index": <upload time>, "obj_name": "<uid>/<did>/0"} as JSON text."""
    if isinstance(raw, str) and raw.startswith("{"):
        try:
            raw = json.loads(raw).get("obj_name")
        except ValueError:
            return None
    return raw if raw and isinstance(raw, str) else None


class MapImage:
    """Rooms, walls, furniture, path, names, dock and robot, drawn once per map download."""

    def __init__(self, data: dict, scale: int = 4):
        w, h = int(data["width"]), int(data["height"])
        if not (0 < w <= MAX_SIDE and 0 < h <= MAX_SIDE):
            raise ValueError(f"map size {w}x{h} out of range")
        # Capped at w*h: extra bytes were cut off before too, and a bomb can't blow up memory.
        cells = zlib.decompressobj().decompress(base64.b64decode(data["map_data"]), w * h)
        img = Image.frombytes("P", (w, h), cells)
        img.putpalette(bytes(_PALETTE))
        img.info["transparency"] = 0
        # Row 0 is origin_y (south); flip so north is up.
        img = img.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
        self._left, self._top = 0, 0
        if bbox := img.getbbox():
            img = img.crop(bbox)
            self._left, self._top = bbox[0], bbox[1]
        if img.width * img.height > MAX_CELLS:
            raise ValueError("map area out of range")
        self._h, self._scale = h, scale
        self._res = _num(data.get("resolution") or 50)  # mm per cell
        if not 5 <= self._res <= 500:
            raise ValueError("map resolution out of range")
        self._ox, self._oy = _num(data.get("origin_x", 0)), _num(data.get("origin_y", 0))
        img = img.convert("RGBA").resize((img.width * scale, img.height * scale),
                                         Image.Resampling.NEAREST)

        self.furniture = []  # {"type", "pos": the 4 corners [x1, y1, ...] in mm}, checked
        for item in _items(data.get("furniture"), MAX_ITEMS):
            try:
                kind, pos = int(_num(item["type"])), [_num(v) for v in item["pos"][:9]]
            except (KeyError, TypeError, ValueError):
                continue
            if len(pos) == 8:
                self.furniture.append({"type": kind, "pos": pos})
        layer = Image.new("RGBA", img.size)  # its own layer: ImageDraw doesn't blend on RGBA
        for item in self.furniture:
            self._furniture(ImageDraw.Draw(layer), item)
        img.alpha_composite(layer)

        draw = ImageDraw.Draw(img)
        paths = data.get("paths")
        line = []
        for p in _items(paths.get("points") if isinstance(paths, dict) else paths, MAX_PATH):
            try:
                line.append(self.to_px(_num(p["x"]), _num(p["y"])))
            except (KeyError, TypeError, ValueError):
                continue
        # In pieces: Pillow holds the GIL for a whole call, which would freeze Home Assistant.
        for i in range(0, len(line) - 1, 200):
            draw.line(line[i:i + 201], fill=PATH_COLOR, width=max(1, scale // 2))
        self._room_names(draw, data.get("room_attrs"))
        self.dock = None
        if data.get("have_pile", True):  # no or unreadable pile_x/pile_y: just no dock
            self.dock = pose({k: data.get(f"pile_{k}") for k in ("x", "y", "yaw")})
        if self.dock:
            self._marker(draw, self.dock, DOCK_COLOR, square=True)
        self.robot = pose(data.get("position"))  # as of this upload
        if self.robot:
            self._marker(draw, self.robot, ROBOT_COLOR)
        self._img = img

    def to_px(self, x_mm: float, y_mm: float) -> tuple[float, float]:
        col = (x_mm - self._ox) / self._res
        row = self._h - (y_mm - self._oy) / self._res  # flipped: north up
        return (col - self._left) * self._scale, (row - self._top) * self._scale

    def _furniture(self, draw, item) -> None:
        corners = [self.to_px(*xy) for xy in zip(item["pos"][::2], item["pos"][1::2])]
        draw.polygon(corners, fill=FURNITURE_FILL, outline=FURNITURE_COLOR, width=max(1, self._scale // 2))
        if item["type"] != BED:
            return
        # Corners start at the item's own top left and go round by the bottom, so the head end is
        # between the last and the first one (deduced from one real bed).
        (ax, ay), (bx, by), _, (dx, dy) = corners
        for left in (0.08, 0.54):
            draw.polygon([(ax + (dx - ax) * u + (bx - ax) * v, ay + (dy - ay) * u + (by - ay) * v)
                          for u, v in ((left, 0.07), (left + 0.38, 0.07), (left + 0.38, 0.27), (left, 0.27))],
                         fill=PILLOW_COLOR, outline=FURNITURE_COLOR)

    def _room_names(self, draw, rooms) -> None:
        try:
            font = ImageFont.load_default(4 * self._scale)
        except (ImportError, OSError):  # Pillow built without FreeType
            return
        for room in _items(rooms, MAX_ITEMS):
            try:
                name = " ".join(str(room["room_name"] or "")[:30].split())  # one line
                x, y = self.to_px(_num(room["name_pos_x"]), _num(room["name_pos_y"]))
            except (KeyError, TypeError, ValueError):
                continue
            # Pillow's built-in font has no accented letters: "Hálószoba" becomes "Haloszoba".
            name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
            half = draw.textlength(name, font=font) / 2 + self._scale
            x = max(half, min(x, draw.im.size[0] - half))  # don't run off the picture
            draw.text((x, y), name, font=font, anchor="mm", fill="white",
                      stroke_width=max(1, self._scale // 2), stroke_fill=(0x33, 0x33, 0x33))

    def _marker(self, draw, pose, color, square=False) -> None:
        x, y = self.to_px(pose[0], pose[1])
        r = max(3.0, ROBOT_RADIUS_MM / self._res * self._scale)
        box = (x - r, y - r, x + r, y + r)
        line = max(2, self._scale * 3 // 4)
        if square:
            draw.rectangle(box, fill=color, outline="white", width=line)
        else:
            draw.ellipse(box, fill=color, outline="white", width=line)
        if pose[2] is not None:  # heading tick; image y grows downward
            a = math.radians(pose[2])
            draw.line([(x, y), (x + math.cos(a) * r * 1.6, y - math.sin(a) * r * 1.6)],
                      fill="white", width=max(2, int(r / 3)))

    def png(self) -> bytes:
        out = io.BytesIO()
        self._img.save(out, "PNG", compress_level=1)  # speed over size: redrawn every 10 s
        return out.getvalue()
